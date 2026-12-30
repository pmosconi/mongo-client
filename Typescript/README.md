# @actvalue/mongo-client

![npm version](https://badgen.net/npm/v/@actvalue/mongo-client)
![npm tot downloads](https://badgen.net/npm/dt/@actvalue/mongo-client)
![npm license](https://badgen.net/npm/license/@actvalue/mongo-client)

Singleton client for MongoDB connection

## Install
```bash
npm i @actvalue/mongo-client
```

## Client Usage

The client is used to create and share MongoDB connection pool.

```javascript
import { mongo } from '@actvalue/mongo-client';

// initialize you connection parameters and optionally set pool size
process.env.MONGO_URL = 'mongo+srv://<your-connection>/database';
process.env.MONGO_POOL_SIZE = "5"; // default value

// create connection pool if not existing already
const db = await mongo.getDb();
const users = db.collection("users");
await users.insertOne({ username: "test123", password: "test123" });

// some other time, some other place in code
// connection pool is reused
const db = await mongo.getDb();
const user = await users.findOne({ username: "test123" });
```

### Client options

`getDb(options)` accepts the [`MongoClientOptions`](https://mongodb.github.io/node-mongodb-native/7.0/interfaces/MongoClientOptions.html) of the MongoDB driver. They override the defaults below; the defaults you don't mention stay in place.

```javascript
const db = await mongo.getDb({ maxPoolSize: 20, serverSelectionTimeoutMS: 5000 });
```

| Option | Default |
| --- | --- |
| `minPoolSize` | `MONGO_POOL_SIZE`, or `5` if not set |
| `connectTimeoutMS` | `30000` |
| `socketTimeoutMS` | `1440000` |
| `maxIdleTimeMS` | `3000` |
| `ignoreUndefined` | `true` |

Options only count for the call that creates the client. Later calls return the existing `Db` and ignore them; to apply new options, call `close()` first.

The driver rejects a `maxPoolSize` lower than `minPoolSize`, so to go below the default set both, e.g. `{ minPoolSize: 1, maxPoolSize: 1 }`.

### Closing the connection

```javascript
await mongo.close();
```

`close()` closes the client and its connection pool, and does nothing if there is no client. The next `getDb()` creates a new client, even if the close has not finished yet. If a connection is in progress, the `getDb()` calls waiting for it are rejected.

### Connection errors

Concurrent `getDb()` calls share one connection attempt. If it fails, all of them are rejected and the next `getDb()` tries again immediately.
