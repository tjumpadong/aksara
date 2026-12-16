from collections.abc import Awaitable, Callable

from aksara.config import Settings, require_database_url
from aksara.repositories.database import PostgresDatabase

type ReadinessCheck = Callable[[], Awaitable[None]]


async def check_database_readiness(settings: Settings) -> None:
    database_url = require_database_url(settings)
    await PostgresDatabase(database_url).ping()


def build_readiness_check(settings: Settings) -> ReadinessCheck:
    async def check() -> None:
        await check_database_readiness(settings)

    return check
