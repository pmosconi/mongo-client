"""Singleton MongoDB client for AWS Lambda and serverless environments."""

from importlib.metadata import version

from mongo_client.client import MongoDbConnection

__version__ = version("actvalue.mongo-client")
__all__ = ["MongoDbConnection"]
