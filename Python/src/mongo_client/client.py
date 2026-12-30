"""MongoDB connection singleton implementation."""

import asyncio
import os
from typing import Any

from pymongo import AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase

CONNECT_TIMEOUT_MS = 30000


class MongoDbConnection:
    """Singleton MongoDB connection manager."""

    def __init__(self) -> None:
        """Initialize the connection manager."""
        self._db: AsyncDatabase[dict[str, Any]] | None = None
        self._lock = asyncio.Lock()
        self._is_connecting = False

    async def _mongo_connect(self, options: dict[str, Any]) -> AsyncDatabase[dict[str, Any]]:
        """Establish a new MongoDB connection.

        Args:
            options: AsyncMongoClient options that override the defaults.

        Returns:
            AsyncDatabase: The connected database instance.

        Raises:
            Exception: If connection fails.
        """
        try:
            self._is_connecting = True

            mongo_url = os.environ.get("MONGO_URL")
            if not mongo_url:
                raise ValueError("MONGO_URL environment variable is required")

            pool_size = int(os.environ.get("MONGO_POOL_SIZE", "5"))

            client_options: dict[str, Any] = {
                "minPoolSize": pool_size,
                "connectTimeoutMS": CONNECT_TIMEOUT_MS,
                "socketTimeoutMS": 1440000,  # 24 minutes
                "maxIdleTimeMS": 3000,
                **options,
            }
            client: AsyncMongoClient[dict[str, Any]] = AsyncMongoClient(mongo_url, **client_options)

            db = client.get_database()
            self._db = db
            self._is_connecting = False
            return db
        except Exception as error:
            print(f"MongoDB connection error: {error}")
            self._db = None
            self._is_connecting = False
            raise

    async def get_db(self, **options: Any) -> AsyncDatabase[dict[str, Any]]:
        """Get the database connection, creating it if necessary.

        This method implements a singleton pattern with concurrent access handling.
        If a connection is being established by another coroutine, this method
        will wait for that connection to complete.

        Args:
            **options: AsyncMongoClient options that override the defaults. They only
                count for the call that creates the client; later calls ignore them.

        Returns:
            AsyncDatabase: The connected database instance.
        """
        if self._db is not None:
            return self._db

        # Wait if another coroutine is connecting
        max_iterations = CONNECT_TIMEOUT_MS // 100
        for _ in range(max_iterations):
            if self._is_connecting:
                await asyncio.sleep(0.1)
            else:
                break

        # Check if connection was established while waiting
        if self._db is not None:
            return self._db

        # Establish connection with lock to prevent race conditions
        async with self._lock:
            # Double-check after acquiring lock
            if self._db is not None:
                return self._db
            return await self._mongo_connect(options)

    async def close(self) -> None:
        """Close the client and its connection pool, if there is one.

        The state is cleared before awaiting, so the next get_db() creates a new
        client even if this close is still pending.
        """
        db, self._db = self._db, None
        if db is not None:
            await db.client.close()
