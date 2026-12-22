import { availableParallelism } from "node:os";

import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import { shareRechartsHelpers } from "./rechartsHelpers";

// Node 26 ships experimental Web Storage: localStorage/sessionStorage exist on
// globalThis but are undefined without --localstorage-file, which stops vitest's
// jsdom environment from installing jsdom's working Storage (existing globals are
// preserved) and binds Storage.prototype spies to the wrong class. Vitest 4 ignores
// poolOptions.*.execArgv, so pass the flag via NODE_OPTIONS — worker processes
// inherit it and start with clean globals, restoring exact Node 22 semantics.
// The flag exists on node >=22.4 (the project floor is 22 LTS).
if (process.env.VITEST) {
  const webstorageFlag = "--no-experimental-webstorage";
  if (!process.env.NODE_OPTIONS?.includes(webstorageFlag)) {
    process.env.NODE_OPTIONS = [process.env.NODE_OPTIONS, webstorageFlag].filter(Boolean).join(" ");
  }
}

export default defineConfig({
  plugins: [react(), shareRechartsHelpers()],
  server: {
    port: 5173
  },
  build: {
    rolldownOptions: {
      output: {
        // Keep the shared runtime cacheable without preloading charts or operator panels.
        codeSplitting: {
          groups: [
            {
              name: "vendor",
              test: /[\\/]node_modules[\\/](react|react-dom|scheduler|i18next|react-i18next|zustand|lucide-react|@floating-ui)[\\/]/
            },
            { name: "core", test: /[\\/]src[\\/](stores|hooks)[\\/]/ },
            // Combine shared UI modules only when the entry already imports them.
            {
              name: "initial-shared",
              test: /[\\/]src[\\/](components|lib)[\\/]/,
              tags: ["$initial"],
              minShareCount: 2
            }
          ]
        }
      }
    },
    chunkSizeWarningLimit: 500
  },
  test: {
    environment: "node",
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["src/test/setup.ts"],
    // axe-driven a11y tests are CPU-bound: ~2-3s in isolation but 5-30s+ when one
    // jsdom worker per core competes for CPU. The vitest defaults (5s timeout,
    // worker per core) made full local runs flaky, so the ceiling is 30s and every
    // test inherits it -- a per-test override below this number is a lower ceiling,
    // not a higher one, and 34 of them used to reintroduce the flake they predated.
    testTimeout: 30000,
    // A flat 8 is a cap on a workstation and an oversubscription on CI: the hosted
    // runners have 4 vCPUs, so eight jsdom forks each got half a core and a 3s axe
    // pass stretched past the timeout. windows-latest failed this way twice on
    // 2026-09-07, on different files each time -- 165s wall for 541s of test CPU
    // plus 452s of environment CPU. Bounding by the real core count keeps the same
    // throughput (the suite is already CPU-saturated) at a fraction of the latency.
    maxWorkers: Math.max(2, Math.min(8, availableParallelism())),
    // Coverage runs only in the dedicated CI job (`npm run test:coverage`):
    // instrumentation multiplies suite runtime, so it stays off the verify path.
    coverage: {
      provider: "v8",
      include: ["src/**/*.{ts,tsx}"],
      exclude: [
        "src/**/*.test.{ts,tsx}",
        "src/test/**",
        "src/lib/generated/**",
        "src/main.tsx"
      ],
      reporter: ["text-summary", "json-summary"],
      // Floors = measured coverage minus ~3 p.p. (2026-07-17 baseline:
      // statements 78.35, branches 70.32, functions 81.5, lines 78.38).
      thresholds: {
        lines: 75,
        statements: 75,
        functions: 78,
        branches: 67
      }
    }
  }
});
