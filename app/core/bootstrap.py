from sqlalchemy import select

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.security import hash_password
from app.models.db import User


async def bootstrap_admin() -> None:
    if not settings.bootstrap_admin_email or not settings.bootstrap_admin_password:
        return

    email = settings.bootstrap_admin_email.strip().lower()
    async with AsyncSessionLocal() as session:
        user = await session.scalar(select(User).where(User.email == email))
        if user is None:
            session.add(
                User(
                    email=email,
                    password_hash=hash_password(settings.bootstrap_admin_password),
                    free_seconds_left=settings.default_free_seconds,
                    role="admin",
                )
            )
        elif user.role != "admin":
            raise RuntimeError(
                "Bootstrap admin email already belongs to a regular user; "
                "remove bootstrap credentials and use an explicit admin promotion procedure"
            )
        await session.commit()
