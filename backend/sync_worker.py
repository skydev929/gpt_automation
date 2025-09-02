from backend.services.weaviate_service import setup_schema

setup_schema()
import asyncio
import logging
import random
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy import select
from backend.config import settings
from backend.models.gmail_account import GmailAccount
from backend.services.gmail_sync_service import sync_account_since

async def _gmail_sync_worker(engine, account_email: str, interval_sec: int = 120):
    logger = logging.getLogger("gmail_sync_worker")
    logger.info(f"[START] Gmail sync worker started for account: {account_email}")
    while True:
        try:
            async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
            async with async_session() as session:
                await sync_account_since(session, account_email, since_hours=1, max_results=50)
        except Exception as e:
            logger.error(f"[acc:{account_email}] sync error: {e}")
        await asyncio.sleep(interval_sec + random.uniform(0, 5))

async def _gmail_sync_supervisor(engine, refresh_sec: int = 60, interval_sec: int = 120):
    logger = logging.getLogger("gmail_sync_supervisor")
    gmail_sync_tasks = {}
    while True:
        try:
            async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
            async with async_session() as session:
                res = await session.execute(
                    select(GmailAccount.email).where(GmailAccount.is_active == True, GmailAccount.is_connected == True)
                )
                active_emails = {row[0] for row in res.all()}
            for acc_email in active_emails:
                if acc_email not in gmail_sync_tasks:
                    gmail_sync_tasks[acc_email] = asyncio.create_task(
                        _gmail_sync_worker(engine, acc_email, interval_sec=interval_sec)
                    )
            for acc_email in list(gmail_sync_tasks.keys()):
                if acc_email not in active_emails:
                    task = gmail_sync_tasks.pop(acc_email, None)
                    if task:
                        task.cancel()
        except Exception as e:
            logger.error(f"supervisor error: {e}")
        await asyncio.sleep(refresh_sec)

def main():
    logging.basicConfig(level=logging.INFO)
    engine = create_async_engine(settings.DATABASE_URL, echo=True)
    loop = asyncio.get_event_loop()
    loop.run_until_complete(_gmail_sync_supervisor(engine, refresh_sec=10, interval_sec=30))

if __name__ == "__main__":
    main()
