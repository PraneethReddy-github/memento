# Architecture

```
Your browser ── 8480 ──► server.py ── password, session ──► host API (api/admin.py) ─┐
                                                                                     ├─► services ─► SQLite
Guests ─► Wi-Fi, tunnel or proxy ── 8420 ──► participant server (api/portal.py) ─────┘       │
                                                                                             ▼
                                                               job queue ─► worker processes (ONNX, FFmpeg)
```

| Folder            | Contents                                                                                             |
| ----------------- | ---------------------------------------------------------------------------------------------------- |
| `backend/memento` | The service: Python, FastAPI, SQLite                                                                 |
| `apps/portal`     | The website for guests: React                                                                        |
| `apps/desktop`    | The host interface (`renderer`), used by the container and by the optional Electron app (`electron`) |
| `packages/ui`     | Controls, colours and the photo grid shared by both websites                                         |
| `tests/e2e`       | Tests with real browsers                                                                             |

## Decisions

**Two servers in one process.** The participant server is a separate application on a separate port and has no host
routes. An error in its access checks cannot reach functions that are not there.

**Unlocking starts the application.** `server.py` holds only the login until the host signs in. Then it opens the master
key and starts the application with it. Requests go to the host API within the process, with an internal token.

**Visibility is one rule.** `services/gallery.py` contains the only SQL condition that decides whether a participant can
see an item. Lists, files, streams and archives all use it.

**Matching proposes, a person decides.** Matching compares a consenting participant only with groups of the same event.
Its result is a suggestion with a state, never a permission.

**The queue is in the database.** Each step of the processing is a row with priority, attempts and state. After a crash
the queue continues. Decoding and recognition run in worker processes, so a damaged file cannot take the service down.

**Originals are read only.** Previews, posters and playable copies are separate files that can be made again at any time.

## Data

The volume contains `memento.db`, `library/` with originals, `cache/` with previews, `models/`, `secure/` with encrypted
reference photos and the locked master key, `uploads/`, `downloads/` and `logs/`. The schema is versioned:
`backend/memento/db/migrations` runs in order at the start.

## Size

Tested with 40,000 items, 30,000 faces and 300 people on 4 virtual cores: the layout of the whole library took 50 to 100
milliseconds, the first page of a list one millisecond, grouping all faces from scratch 8 seconds, with a memory peak of
824 MB.
