"""App startup and shutdown hooks that span several areas."""

from app.bootstrap.services import build_session_sweeper
from app.bootstrap.storage import close_storage, init_storage
from app.bootstrap.whatsapp import close_http_client


async def startup() -> None:
    await init_storage()
    build_session_sweeper().start()


async def shutdown() -> None:
    """Stop the sweeper first (it uses the database), then the WAHA client, then the connections."""
    await build_session_sweeper().stop()
    await close_http_client()
    await close_storage()
