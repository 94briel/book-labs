---
name: cache-flush
description: Empties a store service's cache of exchange rates so that it reloads them. Use when amounts are converted with stale rates; it does not help with failing requests.
metadata:
  owner: platform-team
  version: "1.0"
---

# Cache flush

1. Confirm from the service's telemetry that its cache holds entries.
2. Compare a converted amount with the current rate to confirm the rates are stale.
3. Ask a person to flush the cache; no agent holds the tool that does it.
