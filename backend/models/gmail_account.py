from sqlalchemy import Column, Integer, String, Boolean, DateTime, func, Text, ForeignKey
from backend.models import Base

class GmailAccount(Base):
    __tablename__ = "gmail_accounts"

    id = Column(Integer, primary_key=True, index=True)
    admin_id = Column(Integer, ForeignKey("users.id"), nullable=False)  # Admin who added this account
    
    # Gmail account info
    email = Column(String, unique=True, nullable=False, index=True)
    display_name = Column(String, nullable=True)  # Friendly name for this account
    
    # OAuth tokens
    access_token = Column(Text, nullable=True)
    refresh_token = Column(Text, nullable=True)
    token_expires_at = Column(DateTime(timezone=True), nullable=True)
    
    # Account status
    is_active = Column(Boolean, default=True)
    is_connected = Column(Boolean, default=False)
    
    # Metadata
    created_at = Column(DateTime(timezone=True), server_default=func.now())
