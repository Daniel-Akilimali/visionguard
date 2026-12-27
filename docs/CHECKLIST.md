# Development checklist

Done means implemented and tested as described in [TESTING.md](TESTING.md).

| # | Item | State |
|---|---|---|
| 1 | Reference video analysed | done |
| 2 | Architecture and project structure | done |
| 3 | Camera agent: discovery, selection, capture, reconnection | done; physical unplugging not tried |
| 4 | Face tracking, landmarks, head pose, presence | done; accuracy checked on one person only |
| 5 | Gaze estimation | done; accuracy not measured |
| 6 | Multiple faces | done; not tried with two real people |
| 7 | Event engine: smoothing, durations, merging, escalation | done |
| 8 | Local console, live overlay, consent | done |
| 9 | Cloud backend, authentication, roles, organisations | done |
| 10 | Pairing, tokens, WebSocket, offline queue, synchronisation | done |
| 11 | Dashboard: overview, live, events, sessions, devices, profiles, team, audit, settings | done |
| 12 | Monitoring profiles | done |
| 13 | PDF, CSV, analytics, historical comparison | done |
| 14 | Security, audit log, retention | done; no independent security review |
| 15 | PostgreSQL and migrations | done |
| 16 | Docker, Compose, Caddy | written; **not run** |
| 17 | CI workflow | written; **not run** |
| 18 | Windows desktop package and installer | done; not code-signed |
| 19 | Linux agent | written; **not run** |

## Next

- Run CI, which settles items 16, 17 and 19.
- Validation study with volunteers (steps in TESTING.md).
- Password reset by email, and two-factor sign-in. Neither exists yet: an administrator cannot reset a password.
- Code-signing certificate for the Windows agent.
- Shared connection hub before running more than one API process.
