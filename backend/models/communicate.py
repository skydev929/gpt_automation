from sqlalchemy import Column, Integer, String, DateTime, func, Text
from backend.models import Base


from sqlalchemy import Boolean

class Communicate(Base):
    __tablename__ = "communicates"

    id = Column(Integer, primary_key=True, index=True)
    sender = Column(String, nullable=False)  # Email or contact string
    receiver = Column(String, nullable=False)  # Email or contact string
    message = Column(Text, nullable=False)
    thread_id = Column(Text, nullable=False)
    media_ids = Column(Text, nullable=True)  # JSON string of Media IDs
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    read = Column(Boolean, default=False)  # New field for read/unread status
    message_id = Column(String, nullable=True, index=True)  # Gmail Message-ID header
