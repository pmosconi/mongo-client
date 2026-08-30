import { defineConfig } from 'vitest/config'

export default defineConfig({
  test: {
    // Replaces the old `threads: false`: run test files one at a time so the
    // MongoDB instance isn't shared concurrently. Forces maxWorkers to 1.
    fileParallelism: false,
    testTimeout: 60_000,
  },
})
