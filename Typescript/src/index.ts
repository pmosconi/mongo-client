import { MongoClient, Db, type MongoClientOptions } from 'mongodb';

const connectTimeoutMS = 30000;

// Both describe the current client: set together by getDb(), cleared together by close() or a failed connect
let _client: MongoClient | undefined;
let _connection: Promise<Db> | undefined;

class MongoDbConnection {

  private async mongoConnect(options?: MongoClientOptions): Promise<Db> {
    try {
      const client = new MongoClient(process.env.MONGO_URL!, {
        minPoolSize: process.env.MONGO_POOL_SIZE ? parseInt(process.env.MONGO_POOL_SIZE) : 5,
        connectTimeoutMS,
        socketTimeoutMS: 1440000,
        maxIdleTimeMS: 3000,
        ignoreUndefined: true,
        ...options,
      });
      _client = client;
      await client.connect();
      if (_client !== client) {
        // The driver's close() has no effect during the early phase of a connect (SRV lookup, TLS files),
        // so the connect can still succeed afterwards: close the client again or it would leak.
        client.close().catch(console.error);
        throw new Error('MongoDB client was closed while connecting');
      }
      return client.db();
    } catch (error) {
      console.error(error);
      throw error;
    }
  }

  /**
   * Returns the shared Db, connecting if there is no client yet.
   * @param options override the defaults; only used by the call that creates the client
   */
  getDb(options?: MongoClientOptions): Promise<Db> {
    if (_connection) return _connection;

    const connection = this.mongoConnect(options);
    _connection = connection;
    // Registered before any caller's handler, so a caller that catches the failure can reconnect at once
    connection.catch(() => {
      // After close() the state may already belong to a newer client
      if (_connection === connection) {
        _client = undefined;
        _connection = undefined;
      }
    });
    return connection;
  }

  /**
   * Closes the shared client, if any. The next getDb() creates a new one, even if this close is still pending.
   * Callers waiting for a connect in progress are rejected.
   */
  async close(): Promise<void> {
    const client = _client;
    _client = undefined;
    _connection = undefined;
    await client?.close();
  }
}

const mongo = new MongoDbConnection();
export { mongo };
