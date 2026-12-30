"""Tests for MongoDB client singleton."""

import asyncio
import os
from collections.abc import AsyncGenerator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pymongo.errors import InvalidOperation

from mongo_client import MongoDbConnection


@pytest.fixture
async def mongo() -> AsyncGenerator[MongoDbConnection]:
    """Create a MongoDB connection instance for testing."""
    instance = MongoDbConnection()
    yield instance
    # Reset the state after each test
    instance._db = None
    instance._is_connecting = False


@pytest.fixture(autouse=True)
async def setup_env() -> AsyncGenerator[None]:
    """Set up test environment variables."""
    os.environ["MONGO_URL"] = "mongodb://localhost:27017/testdb"
    os.environ["MONGO_POOL_SIZE"] = "10"
    yield


@pytest.fixture
def mock_client() -> MagicMock:
    """Create a mock MongoDB client."""
    mock_db = MagicMock()
    mock_client = MagicMock()
    mock_client.get_database.return_value = mock_db
    return mock_client


@pytest.mark.unit
@patch("mongo_client.client.AsyncMongoClient")
async def test_mongo_client_basic(
    mock_mongo_client: MagicMock, mock_client: MagicMock, mongo: MongoDbConnection
) -> None:
    """Test basic MongoDB client functionality."""
    # Setup mock
    mock_mongo_client.return_value = mock_client
    mock_db = mock_client.get_database.return_value
    mock_collection = MagicMock()
    mock_db.__getitem__.return_value = mock_collection

    # Mock insert_one
    mock_result = MagicMock()
    mock_result.inserted_id = "test_id"
    mock_collection.insert_one = AsyncMock(return_value=mock_result)

    # Mock find
    mock_cursor = MagicMock()
    mock_cursor.to_list = AsyncMock(return_value=[{"username": "test123", "password": "test123"}])
    mock_collection.find.return_value = mock_cursor

    # Mock delete_many
    mock_collection.delete_many = AsyncMock()

    # Test
    db = await mongo.get_db()
    assert db is mock_db

    users = db["users"]
    result = await users.insert_one({"username": "test123", "password": "test123"})
    assert result.inserted_id is not None

    docs = await users.find({"username": "test123"}).to_list(length=None)
    assert len(docs) == 1
    assert docs[0]["username"] == "test123"

    # Cleanup
    await users.delete_many({"username": "test123"})


@pytest.mark.unit
@patch("mongo_client.client.AsyncMongoClient")
async def test_mongo_client_reuse(
    mock_mongo_client: MagicMock, mock_client: MagicMock, mongo: MongoDbConnection
) -> None:
    """Test that the same connection is reused."""
    # Setup mock
    mock_mongo_client.return_value = mock_client
    mock_db = mock_client.get_database.return_value
    mock_collection = MagicMock()
    mock_db.__getitem__.return_value = mock_collection

    # Mock operations
    mock_collection.insert_one = AsyncMock()
    mock_collection.find_one = AsyncMock(return_value={"username": "test123"})
    mock_collection.delete_many = AsyncMock()

    # Test
    db1 = await mongo.get_db()
    users = db1["users1"]
    await users.insert_one({"username": "test123", "password": "test123"})

    db2 = await mongo.get_db()
    users2 = db2["users1"]
    result = await users2.find_one({"username": "test123"})
    assert result is not None

    # Verify same database instance
    assert db1 is db2

    # Cleanup
    await users.delete_many({"username": "test123"})


@pytest.mark.unit
@patch("mongo_client.client.AsyncMongoClient")
async def test_mongo_client_concurrent_reuse(
    mock_mongo_client: MagicMock, mock_client: MagicMock, mongo: MongoDbConnection
) -> None:
    """Test concurrent connections return the same instance."""
    # Setup mock
    mock_mongo_client.return_value = mock_client
    mock_db = mock_client.get_database.return_value
    mock_collection = MagicMock()
    mock_db.__getitem__.return_value = mock_collection

    # Mock operations
    mock_collection.insert_one = AsyncMock()
    mock_collection.find_one = AsyncMock(return_value={"username": "test123"})
    mock_collection.delete_many = AsyncMock()

    # Request connections concurrently
    db1, db2 = await asyncio.gather(mongo.get_db(), mongo.get_db())

    users = db1["users2"]
    await users.insert_one({"username": "test123", "password": "test123"})

    users2 = db2["users2"]
    result = await users2.find_one({"username": "test123"})
    assert result is not None

    # Verify same database instance
    assert db1 is db2

    # Cleanup
    await users.delete_many({"username": "test123"})


@pytest.mark.unit
async def test_defaults_without_options(
    mongo: MongoDbConnection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that the defaults apply when no options are given."""
    monkeypatch.delenv("MONGO_POOL_SIZE")

    # A real client: it does not connect until the first operation
    db = await mongo.get_db()
    pool_options = db.client.options.pool_options
    assert pool_options.min_pool_size == 5
    assert pool_options.connect_timeout == 30
    assert pool_options.socket_timeout == 1440
    assert pool_options.max_idle_time_seconds == 3


@pytest.mark.unit
async def test_options_override_defaults(mongo: MongoDbConnection) -> None:
    """Test that options override the defaults, the others stay and later calls are ignored."""
    db = await mongo.get_db(minPoolSize=1, maxIdleTimeMS=5000, appname="options-test")
    pool_options = db.client.options.pool_options
    assert pool_options.min_pool_size == 1  # wins over MONGO_POOL_SIZE too
    assert pool_options.max_idle_time_seconds == 5
    assert pool_options.appname == "options-test"
    assert pool_options.connect_timeout == 30
    assert pool_options.socket_timeout == 1440

    assert await mongo.get_db(minPoolSize=2) is db
    assert db.client.options.pool_options.min_pool_size == 1


@pytest.mark.unit
async def test_close_without_client(mongo: MongoDbConnection) -> None:
    """Test that close does nothing when there is no client."""
    await mongo.close()
    assert mongo._db is None


@pytest.mark.unit
async def test_get_db_after_close(mongo: MongoDbConnection) -> None:
    """Test that close closes the client and the next get_db creates a new one."""
    db1 = await mongo.get_db()
    await mongo.close()
    with pytest.raises(InvalidOperation):
        await db1.command("ping")

    db2 = await mongo.get_db(minPoolSize=1)
    assert db2.client is not db1.client
    assert db2.client.options.pool_options.min_pool_size == 1
    await mongo.close()


@pytest.mark.unit
async def test_get_db_while_close_hangs(mongo: MongoDbConnection) -> None:
    """Test that a pending close neither blocks nor clears the next client."""
    db1 = await mongo.get_db()
    started, release = asyncio.Event(), asyncio.Event()

    async def hanging_close() -> None:
        started.set()
        await release.wait()

    with patch.object(db1.client, "close", hanging_close):
        closing = asyncio.create_task(mongo.close())
        await started.wait()
        db2 = await mongo.get_db()
        assert db2 is not db1

        release.set()
        await closing

    assert await mongo.get_db() is db2
    await db1.client.close()
    await mongo.close()
