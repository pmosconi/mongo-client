import { createServer, type AddressInfo } from "node:net";
import { MongoClient } from "mongodb";
import { expect, test, beforeAll, afterAll, afterEach, describe, vi } from "vitest";
import { setup, teardown } from "vitest-mongodb";
import { mongo } from "../src/index";

declare global {
  var __MONGO_URI__: string;
}
 
beforeAll(async () => {
  await setup();
  process.env.MONGO_URL = `${globalThis.__MONGO_URI__}testdb`;
  process.env.MONGO_POOL_SIZE = "10";
});

afterAll(async () => {
  await mongo.close();
  await teardown();
});

// check basic functionality
test("mongo-client", async () => {
  const db = await mongo.getDb();
  let collections = await db.listCollections().toArray();
  expect(collections.length).toBe(0);

  const users = db.collection("users");
  await users.insertOne({ username: "test123", password: "test123" });
  const docs = await users.find({ username: "test123" }).toArray();
  expect(docs.length).toBe(1);
  
  collections = await db.listCollections().toArray();
  expect(collections.length).toBe(1);
});

// check reusing the same connection
test("mongo-client reuse", async () => {
  const db = await mongo.getDb();
  const users = db.collection("users1");
  await users.insertOne({ username: "test123", password: "test123" });

  const db1 = await mongo.getDb();
  const users1 = db1.collection("users1");
  await users1.findOne({ username: "test123" });

  expect(db).toEqual(db1);
});

// check concurrent connections
test("mongo-client concurrent reuse", async () => {
  const [db, db1] = await Promise.all([mongo.getDb(), mongo.getDb()]);

  const users = db.collection("users2");
  await users.insertOne({ username: "test123", password: "test123" });

  const users1 = db1.collection("users2");
  await users1.findOne({ username: "test123" });

  expect(db).toEqual(db1);
});

describe("options, close and reconnect", () => {
  // nothing listens on port 1, so connecting fails after serverSelectionTimeoutMS
  const unreachableUrl = "mongodb://127.0.0.1:1/testdb";
  const goodUrl = () => `${globalThis.__MONGO_URI__}testdb`;

  beforeAll(() => mongo.close());

  afterEach(async () => {
    vi.restoreAllMocks();
    process.env.MONGO_URL = goodUrl();
    process.env.MONGO_POOL_SIZE = "10";
    await mongo.close();
  });

  test("defaults are unchanged without options", async () => {
    delete process.env.MONGO_POOL_SIZE;
    const { client } = await mongo.getDb();
    expect(client.options).toMatchObject({
      minPoolSize: 5,
      connectTimeoutMS: 30000,
      socketTimeoutMS: 1440000,
      maxIdleTimeMS: 3000,
      ignoreUndefined: true,
    });
  });

  test("options override the defaults and the others stay", async () => {
    const db = await mongo.getDb({ minPoolSize: 1, maxIdleTimeMS: 5000, appName: "options-test" });
    expect(db.client.options).toMatchObject({
      minPoolSize: 1, // wins over MONGO_POOL_SIZE too
      maxIdleTimeMS: 5000,
      appName: "options-test",
      connectTimeoutMS: 30000,
      socketTimeoutMS: 1440000,
      ignoreUndefined: true,
    });

    // options of later calls are ignored
    expect(await mongo.getDb({ minPoolSize: 2 })).toBe(db);
    expect(db.client.options.minPoolSize).toBe(1);
  });

  test("close() does nothing without a client", async () => {
    const close = vi.spyOn(MongoClient.prototype, "close");
    await expect(mongo.close()).resolves.toBeUndefined();
    expect(close).not.toHaveBeenCalled();
  });

  test("getDb() after close() gives a different, working client", async () => {
    const db = await mongo.getDb();
    await mongo.close();
    const db1 = await mongo.getDb();

    expect(db1).not.toBe(db);
    expect(db1.client).not.toBe(db.client);
    expect(await db1.command({ ping: 1 })).toMatchObject({ ok: 1 });
  });

  test("getDb() works while a close() hangs", async () => {
    const db = await mongo.getDb();
    const close = vi.spyOn(db.client, "close").mockReturnValue(new Promise(() => {}));
    void mongo.close();
    const db1 = await mongo.getDb();

    expect(close).toHaveBeenCalledOnce();
    expect(db1.client).not.toBe(db.client);
    expect(await db1.command({ ping: 1 })).toMatchObject({ ok: 1 });

    close.mockRestore();
    await db.client.close();
  });

  test("a failed connect rejects all callers and the next getDb() connects at once", async () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});
    process.env.MONGO_URL = unreachableUrl;
    const calls = [mongo.getDb({ serverSelectionTimeoutMS: 200 }), mongo.getDb(), mongo.getDb()];
    expect(calls[1]).toBe(calls[0]);
    expect(calls[2]).toBe(calls[0]);

    const results = await Promise.allSettled(calls);
    expect(results.map((r) => r.status)).toEqual(["rejected", "rejected", "rejected"]);
    expect(consoleError).toHaveBeenCalledOnce();

    process.env.MONGO_URL = goodUrl();
    const start = Date.now();
    const db = await mongo.getDb();
    expect(Date.now() - start).toBeLessThan(5000); // it used to poll for 30 s
    expect(await db.command({ ping: 1 })).toMatchObject({ ok: 1 });
  });

  test("getDb() recovers from an invalid MONGO_URL", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    process.env.MONGO_URL = "not-a-mongo-url"; // the MongoClient constructor throws
    await expect(mongo.getDb()).rejects.toThrow();

    process.env.MONGO_URL = goodUrl();
    expect(await (await mongo.getDb()).command({ ping: 1 })).toMatchObject({ ok: 1 });
  });

  test("close() during a connect that fails does not disturb the next client", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    // accepts connections but never answers, so the connect stays in progress
    const server = createServer((socket) => socket.on("error", () => {}));
    await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
    try {
      process.env.MONGO_URL = `mongodb://127.0.0.1:${(server.address() as AddressInfo).port}/testdb`;
      const accepted = new Promise((resolve) => server.once("connection", resolve));
      const stale = expect(mongo.getDb()).rejects.toThrow();
      await accepted;

      const closing = mongo.close();
      process.env.MONGO_URL = goodUrl();
      const next = mongo.getDb();
      await Promise.all([stale, closing]);

      expect(mongo.getDb()).toBe(next);
      expect(await (await next).command({ ping: 1 })).toMatchObject({ ok: 1 });
    } finally {
      server.close();
    }
  });

  test("close() during a connect that still succeeds does not leak the old client", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    // hold the connect before the driver creates its topology, as a slow SRV lookup does
    const connect = MongoClient.prototype.connect;
    let release!: () => void;
    const held = new Promise<void>((resolve) => { release = resolve; });
    let staleClient!: MongoClient;
    vi.spyOn(MongoClient.prototype, "connect").mockImplementationOnce(async function (this: MongoClient) {
      staleClient = this;
      await held;
      return connect.call(this);
    });

    const stale = expect(mongo.getDb()).rejects.toThrow("closed while connecting");
    await mongo.close();
    const next = mongo.getDb();
    const db = await next;

    const topologyClosed = new Promise((resolve) => staleClient.once("topologyClosed", resolve));
    release();
    await stale;
    await topologyClosed;

    expect(mongo.getDb()).toBe(next);
    expect(db.client).not.toBe(staleClient);
    expect(await db.command({ ping: 1 })).toMatchObject({ ok: 1 });
  });
});
