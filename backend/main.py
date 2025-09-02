# CCC1/backend/main.py
import asyncio
import logging
import random

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import select

from backend.api.v1 import auth, media, n8n, chat, communicate
from backend.models import Base
from backend.config import settings
from backend.models.user import User
from backend.services.auth_service import AuthService
from backend.services.weaviate_service import setup_schema

# Gmail sync imports
from backend.models.gmail_account import GmailAccount
from backend.services.gmail_sync_service import sync_account_since

app = FastAPI()

origins = [
    "http://localhost:3000",  # React dev
    "http://localhost:5173",  # Vite dev
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


async def _gmail_sync_worker(app, account_id: int, interval_sec: int = 120):
    """
    Per-account lightweight poller. Default: every 120s (2 minutes).
    """
    logger = logging.getLogger("gmail_sync_worker")

    # Local import to avoid circulars at module import time on some runners
    from sqlalchemy.ext.asyncio import AsyncSession
    from sqlalchemy.orm import sessionmaker

    while True:
        try:
            async_session = sessionmaker(app.state.engine, class_=AsyncSession, expire_on_commit=False)
            async with async_session() as session:
                # Pull small window, small batch to keep light and near real-time
                await sync_account_since(session, account_id, since_hours=1, max_results=50)
        except Exception as e:
            logger.error(f"[acc:{account_id}] sync error: {e}")

        # Small jitter to avoid thundering herd if many accounts start at once
        await asyncio.sleep(interval_sec + random.uniform(0, 5))


async def _gmail_sync_supervisor(app, refresh_sec: int = 60, interval_sec: int = 120):
    """
    Supervises per-account workers. Refreshes active accounts list every refresh_sec.
    Starts/stops workers as accounts are connected/disconnected.
    """
    logger = logging.getLogger("gmail_sync_supervisor")

    from sqlalchemy.ext.asyncio import AsyncSession
    from sqlalchemy.orm import sessionmaker

    app.state.gmail_sync_tasks = {}

    while True:
        try:
            async_session = sessionmaker(app.state.engine, class_=AsyncSession, expire_on_commit=False)
            async with async_session() as session:
                res = await session.execute(
                    select(GmailAccount.email).where(GmailAccount.is_active == True, GmailAccount.is_connected == True)
                )
                active_emails = {row[0] for row in res.all()}

            # Start workers for new accounts
            for acc_email in active_emails:
                if acc_email not in app.state.gmail_sync_tasks:
                    app.state.gmail_sync_tasks[accacc_email_id] = asyncio.create_task(
                        _gmail_sync_worker(app, acc_email, interval_sec=interval_sec)
                    )

            # Stop workers for accounts no longer active/connected
            for acc_email in list(app.state.gmail_sync_tasks.keys()):
                if acc_email not in active_ids:
                    task = app.state.gmail_sync_tasks.pop(acc_email, None)
                    if task:
                        task.cancel()

        except Exception as e:
            logger.error(f"supervisor error: {e}")

        await asyncio.sleep(refresh_sec)


@app.on_event("startup")
async def on_startup():
    setup_schema()

    engine = create_async_engine(settings.DATABASE_URL, echo=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Keep engine for background tasks
    app.state.engine = engine

    # Seed default admin user
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with async_session() as session:
        result = await session.execute(User.__table__.select().where(User.email == "admin@example.com"))
        admin = result.first()
        if not admin:
            admin_user = User(
                email="admin@example.com",
                hashed_password=AuthService.hash_password("admin123"),
                is_active=True,
                role="admin",
            )
            session.add(admin_user)
            await session.commit()

    # Gmail sync supervisor is now run as a separate process. See sync_worker.py for details.
    # (No longer started in FastAPI process)


@app.on_event("shutdown")
async def on_shutdown():
    tasks = getattr(app.state, "gmail_sync_tasks", {})
    for t in tasks.values():
        t.cancel()


# Routers
app.include_router(auth.router, prefix="/api/v1")
app.include_router(media.router, prefix="/api/v1")
app.include_router(n8n.router, prefix="/api/v1")
app.include_router(chat.router, prefix="/api/v1")
app.include_router(communicate.router, prefix="/api/v1")