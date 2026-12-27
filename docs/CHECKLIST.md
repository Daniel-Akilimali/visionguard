# Development checklist

Done means implemented and tested as described in [TESTING.md](TESTING.md).

| # | Item | State |
|---|---|---|
| 1 | Reference video analysed | done |
| 2 | Architecture and project structure | done |
| 3 | Camera agent: discovery, selection, capture, reconnection | done; physical unplugging not tried |
| 4 | Face tracking, landmarks, head pose, presence | done; accuracy checked on one person only |
| 5 | Gaze estimation | done; accuracy not measured |
| 6 | Multiple faces | done; measured on photos, not tried with two people at the webcam |
| 7 | Event engine: smoothing, durations, merging, escalation | done |
| 8 | Local console, live overlay, consent | done |
| 9 | Cloud backend, authentication, roles, organisations | done |
| 10 | Pairing, tokens, WebSocket, offline queue, synchronisation | done |
| 11 | Dashboard: overview, live, events, sessions, devices, profiles, team, audit, settings | done |
| 12 | Monitoring profiles | done |
| 13 | PDF, CSV, analytics, historical comparison | done |
| 14 | Security, audit log, retention | done; no independent security review |
| 15 | PostgreSQL and migrations | done |
| 16 | Docker, Compose, Caddy | done in CI; not tried on a public server |
| 17 | CI workflow | done |
| 18 | Windows desktop package and installer | done; not code-signed |
| 19 | Linux agent | tests pass in CI; not tried with a webcam |
| 20 | Vercel hosting, several API instances | done |
| 21 | Phone detection | done; measured on photos, not tried with a phone at the webcam |

## Next

- Validation study with volunteers (steps in TESTING.md).
- Password reset by email, and two-factor sign-in. Neither exists yet: an administrator cannot reset a password.
- Code-signing certificate for the Windows agent.

