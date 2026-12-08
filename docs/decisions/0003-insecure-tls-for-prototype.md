# 0003: Skip TLS certificate verification in the prototype

Date: 2026-12-08. Status: accepted for the prototype only.

## Context
The server's hostname and CA are not decided yet. Pinning a CA certificate requires
knowing them.

## Decision
The firmware calls `secureClient.setInsecure()`. Traffic is encrypted but the server's
identity is not checked.

## Consequences
- Someone on the same network could impersonate the server and read the device token.
- Replace with `secureClient.setCACert(...)` (pin the server's root CA) before using this
  outside a hobby setup, and update [../firmware.md](../firmware.md).
