-- Timestamps ending in _at are UTC milliseconds. assets.captured_at is the local wall-clock time of capture.

CREATE TABLE settings (
  key        TEXT PRIMARY KEY,
  value      TEXT NOT NULL,
  updated_at INTEGER NOT NULL
) WITHOUT ROWID;

CREATE TABLE events (
  id             TEXT PRIMARY KEY,
  name           TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
  description    TEXT NOT NULL DEFAULT '',
  theme          TEXT NOT NULL DEFAULT '',
  location       TEXT NOT NULL DEFAULT '',
  start_date     TEXT,
  end_date       TEXT,
  cover_asset_id TEXT REFERENCES assets(id) ON DELETE SET NULL,
  status         TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
  policy         TEXT NOT NULL DEFAULT '{}',
  wrapped_key    BLOB NOT NULL,
  jobs_paused    INTEGER NOT NULL DEFAULT 0,
  biometrics_purged_at INTEGER,
  created_at     INTEGER NOT NULL,
  updated_at     INTEGER NOT NULL,
  archived_at    INTEGER
);

-- Participants, consent and access ------------------------------------------------------------------

CREATE TABLE participants (
  id            TEXT PRIMARY KEY,
  event_id      TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  display_name  TEXT NOT NULL CHECK (length(display_name) BETWEEN 1 AND 80),
  status        TEXT NOT NULL CHECK (status IN ('pending', 'active', 'blocked')),
  registration  TEXT NOT NULL DEFAULT 'undecided' CHECK (registration IN ('undecided', 'face', 'manual')),
  match_state   TEXT NOT NULL DEFAULT 'none'
                CHECK (match_state IN ('none', 'waiting', 'review', 'linked', 'no_match')),
  invitation_id TEXT REFERENCES invitations(id) ON DELETE SET NULL,
  note          TEXT NOT NULL DEFAULT '',
  created_at    INTEGER NOT NULL,
  approved_at   INTEGER,
  last_seen_at  INTEGER,
  expires_at    INTEGER,
  UNIQUE (id, event_id)
);
CREATE INDEX participants_event ON participants(event_id, status);

CREATE TABLE invitations (
  id               TEXT PRIMARY KEY,
  event_id         TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  kind             TEXT NOT NULL CHECK (kind IN ('event', 'individual', 'device')),
  label            TEXT NOT NULL DEFAULT '',
  participant_id   TEXT REFERENCES participants(id) ON DELETE CASCADE,
  token_hash       TEXT NOT NULL UNIQUE,
  token_sealed     BLOB,
  pin_hash         TEXT,
  require_approval INTEGER NOT NULL DEFAULT 1,
  max_uses         INTEGER,
  uses             INTEGER NOT NULL DEFAULT 0,
  expires_at       INTEGER,
  revoked_at       INTEGER,
  created_at       INTEGER NOT NULL,
  CHECK (kind != 'device' OR participant_id IS NOT NULL)
);
CREATE INDEX invitations_event ON invitations(event_id, created_at);

CREATE TABLE sessions (
  id             TEXT PRIMARY KEY,
  participant_id TEXT NOT NULL REFERENCES participants(id) ON DELETE CASCADE,
  token_hash     TEXT NOT NULL UNIQUE,
  csrf_token     TEXT NOT NULL,
  user_agent     TEXT NOT NULL DEFAULT '',
  created_at     INTEGER NOT NULL,
  last_seen_at   INTEGER NOT NULL,
  expires_at     INTEGER NOT NULL,
  revoked_at     INTEGER
);
CREATE INDEX sessions_participant ON sessions(participant_id);

CREATE TABLE consents (
  id             TEXT PRIMARY KEY,
  event_id       TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  participant_id TEXT NOT NULL REFERENCES participants(id) ON DELETE CASCADE,
  purpose        TEXT NOT NULL CHECK (purpose IN ('face_matching', 'privacy_notice')),
  granted        INTEGER NOT NULL,
  notice_version TEXT NOT NULL,
  notice_sha256  TEXT NOT NULL,
  created_at     INTEGER NOT NULL,
  withdrawn_at   INTEGER
);
CREATE INDEX consents_participant ON consents(participant_id, purpose);

-- Media ----------------------------------------------------------------------------------------------

CREATE TABLE assets (
  id              TEXT PRIMARY KEY,
  event_id        TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  kind            TEXT NOT NULL CHECK (kind IN ('photo', 'video')),
  original_name   TEXT NOT NULL,
  mime            TEXT NOT NULL,
  size            INTEGER NOT NULL,
  sha256          TEXT NOT NULL,
  captured_at     TEXT NOT NULL,
  captured_source TEXT NOT NULL DEFAULT 'file' CHECK (captured_source IN ('exif', 'container', 'file', 'host')),
  added_at        INTEGER NOT NULL,
  width           INTEGER,
  height          INTEGER,
  duration_ms     INTEGER,
  color           TEXT,
  status          TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'ready', 'error')),
  error           TEXT,
  missing         INTEGER NOT NULL DEFAULT 0,
  source          TEXT NOT NULL DEFAULT 'host' CHECK (source IN ('host', 'watch', 'contribution')),
  contributor_id  TEXT REFERENCES participants(id) ON DELETE SET NULL,
  contributor_name TEXT,
  approval        TEXT NOT NULL DEFAULT 'approved' CHECK (approval IN ('approved', 'pending', 'rejected')),
  -- Host decision that overrides every sharing rule.
  excluded        INTEGER NOT NULL DEFAULT 0,
  -- 1 while the item shows someone who opted out, 2 when that must outlive the deleted face data.
  privacy_hold    INTEGER NOT NULL DEFAULT 0,
  hold_override   INTEGER NOT NULL DEFAULT 0,
  featured        INTEGER NOT NULL DEFAULT 0,
  face_count      INTEGER,
  phash           INTEGER,
  sharpness       REAL,
  brightness      REAL,
  quality         REAL,
  trashed_at      INTEGER,
  UNIQUE (event_id, sha256)
);
CREATE INDEX assets_timeline ON assets(event_id, trashed_at, captured_at DESC, id);
CREATE INDEX assets_all_timeline ON assets(trashed_at, captured_at DESC, id);
CREATE INDEX assets_added ON assets(event_id, added_at DESC);
CREATE INDEX assets_contributor ON assets(contributor_id) WHERE contributor_id IS NOT NULL;
CREATE INDEX assets_approval ON assets(event_id, approval) WHERE approval != 'approved';
CREATE INDEX assets_status ON assets(status) WHERE status != 'ready';

CREATE TABLE asset_files (
  asset_id        TEXT PRIMARY KEY REFERENCES assets(id) ON DELETE CASCADE,
  storage         TEXT NOT NULL CHECK (storage IN ('managed', 'referenced')),
  -- Relative to the library root when managed, absolute when referenced.
  path            TEXT NOT NULL,
  source_path     TEXT,
  mtime_ns        INTEGER NOT NULL DEFAULT 0,
  last_checked_at INTEGER
);
CREATE INDEX asset_files_source ON asset_files(source_path);

CREATE TABLE asset_metadata (
  asset_id     TEXT PRIMARY KEY REFERENCES assets(id) ON DELETE CASCADE,
  orientation  INTEGER,
  camera_make  TEXT,
  camera_model TEXT,
  lens         TEXT,
  iso          INTEGER,
  aperture     REAL,
  exposure     TEXT,
  focal_length REAL,
  latitude     REAL,
  longitude    REAL,
  altitude     REAL,
  city         TEXT,
  region       TEXT,
  country      TEXT,
  container    TEXT,
  video_codec  TEXT,
  audio_codec  TEXT,
  pixel_format TEXT,
  frame_rate   REAL,
  bitrate      INTEGER,
  rotation     INTEGER
);
CREATE INDEX asset_metadata_gps ON asset_metadata(latitude, longitude) WHERE latitude IS NOT NULL;
CREATE INDEX asset_metadata_place ON asset_metadata(country, city) WHERE city IS NOT NULL;

CREATE TABLE renditions (
  asset_id   TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  kind       TEXT NOT NULL CHECK (kind IN ('thumb', 'preview', 'proxy')),
  path       TEXT NOT NULL,
  mime       TEXT NOT NULL,
  width      INTEGER NOT NULL,
  height     INTEGER NOT NULL,
  size       INTEGER NOT NULL,
  created_at INTEGER NOT NULL,
  PRIMARY KEY (asset_id, kind)
) WITHOUT ROWID;

-- Which analysis already ran on which model, so that unchanged media is never processed twice.
CREATE TABLE analysis_state (
  asset_id   TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  stage      TEXT NOT NULL,
  version    TEXT NOT NULL,
  updated_at INTEGER NOT NULL,
  PRIMARY KEY (asset_id, stage)
) WITHOUT ROWID;

CREATE TABLE asset_embeddings (
  asset_id TEXT PRIMARY KEY REFERENCES assets(id) ON DELETE CASCADE,
  event_id TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  model    TEXT NOT NULL,
  vector   BLOB NOT NULL
);
CREATE INDEX asset_embeddings_event ON asset_embeddings(event_id);

-- Faces ----------------------------------------------------------------------------------------------

CREATE TABLE clusters (
  id           TEXT PRIMARY KEY,
  event_id     TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  state        TEXT NOT NULL DEFAULT 'anonymous' CHECK (state IN ('anonymous', 'hidden', 'opted_out')),
  cover_face_id TEXT REFERENCES faces(id) ON DELETE SET NULL,
  face_count   INTEGER NOT NULL DEFAULT 0,
  asset_count  INTEGER NOT NULL DEFAULT 0,
  cohesion     REAL,
  created_at   INTEGER NOT NULL,
  updated_at   INTEGER NOT NULL,
  UNIQUE (id, event_id)
);
CREATE INDEX clusters_event ON clusters(event_id, state, asset_count DESC);

CREATE TABLE faces (
  id          TEXT PRIMARY KEY,
  event_id    TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  asset_id    TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  cluster_id  TEXT REFERENCES clusters(id) ON DELETE SET NULL,
  -- 'host' assignments are never changed by automatic grouping.
  assigned_by TEXT CHECK (assigned_by IN ('auto', 'host')),
  similarity  REAL,
  x REAL NOT NULL, y REAL NOT NULL, w REAL NOT NULL, h REAL NOT NULL,
  score       REAL NOT NULL,
  quality     REAL NOT NULL,
  frame_ms    INTEGER,
  track       INTEGER,
  ignored     INTEGER NOT NULL DEFAULT 0,
  created_at  INTEGER NOT NULL
);
CREATE INDEX faces_asset ON faces(asset_id);
CREATE INDEX faces_cluster ON faces(cluster_id, quality DESC);
CREATE INDEX faces_event_unassigned ON faces(event_id) WHERE cluster_id IS NULL;

CREATE TABLE face_embeddings (
  face_id  TEXT PRIMARY KEY REFERENCES faces(id) ON DELETE CASCADE,
  event_id TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  model    TEXT NOT NULL,
  vector   BLOB NOT NULL
);
CREATE INDEX face_embeddings_event ON face_embeddings(event_id);

CREATE TABLE face_crops (
  face_id TEXT PRIMARY KEY REFERENCES faces(id) ON DELETE CASCADE,
  image   BLOB NOT NULL
);

-- "This face is not that person", so that a correction survives later grouping runs.
CREATE TABLE face_rejections (
  face_id    TEXT NOT NULL REFERENCES faces(id) ON DELETE CASCADE,
  cluster_id TEXT NOT NULL REFERENCES clusters(id) ON DELETE CASCADE,
  PRIMARY KEY (face_id, cluster_id)
) WITHOUT ROWID;

CREATE TABLE cluster_distinct (
  a TEXT NOT NULL REFERENCES clusters(id) ON DELETE CASCADE,
  b TEXT NOT NULL REFERENCES clusters(id) ON DELETE CASCADE,
  PRIMARY KEY (a, b),
  CHECK (a < b)
) WITHOUT ROWID;

CREATE TABLE video_appearances (
  id        INTEGER PRIMARY KEY,
  asset_id  TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  face_id   TEXT NOT NULL REFERENCES faces(id) ON DELETE CASCADE,
  start_ms  INTEGER NOT NULL,
  end_ms    INTEGER NOT NULL,
  samples   INTEGER NOT NULL
);
CREATE INDEX video_appearances_asset ON video_appearances(asset_id, start_ms);
CREATE INDEX video_appearances_face ON video_appearances(face_id);

CREATE TABLE reference_images (
  id             TEXT PRIMARY KEY,
  participant_id TEXT NOT NULL REFERENCES participants(id) ON DELETE CASCADE,
  event_id       TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  source         TEXT NOT NULL CHECK (source IN ('camera', 'upload')),
  file           TEXT,
  quality        REAL NOT NULL,
  model          TEXT NOT NULL,
  vector         BLOB NOT NULL,
  created_at     INTEGER NOT NULL
);
CREATE INDEX reference_images_participant ON reference_images(participant_id);

CREATE TABLE participant_clusters (
  participant_id TEXT NOT NULL REFERENCES participants(id) ON DELETE CASCADE,
  cluster_id     TEXT NOT NULL REFERENCES clusters(id) ON DELETE CASCADE,
  similarity     REAL,
  state          TEXT NOT NULL CHECK (state IN ('pending', 'approved', 'rejected')),
  decided_by     TEXT CHECK (decided_by IN ('host', 'policy')),
  created_at     INTEGER NOT NULL,
  decided_at     INTEGER,
  PRIMARY KEY (participant_id, cluster_id)
) WITHOUT ROWID;
-- One cluster is one person, so it can belong to at most one participant.
CREATE UNIQUE INDEX participant_clusters_owner ON participant_clusters(cluster_id) WHERE state = 'approved';

CREATE TABLE participant_assets (
  participant_id TEXT NOT NULL REFERENCES participants(id) ON DELETE CASCADE,
  asset_id       TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  source         TEXT NOT NULL CHECK (source IN ('face', 'manual')),
  state          TEXT NOT NULL CHECK (state IN ('pending', 'approved', 'rejected')),
  similarity     REAL,
  decided_by     TEXT CHECK (decided_by IN ('host', 'policy')),
  created_at     INTEGER NOT NULL,
  PRIMARY KEY (participant_id, asset_id)
) WITHOUT ROWID;
CREATE INDEX participant_assets_asset ON participant_assets(asset_id);
CREATE INDEX participant_assets_state ON participant_assets(participant_id, state);

-- Organisation ---------------------------------------------------------------------------------------

CREATE TABLE categories (
  id         TEXT PRIMARY KEY,
  key        TEXT UNIQUE,
  name       TEXT NOT NULL,
  builtin    INTEGER NOT NULL DEFAULT 0,
  source     TEXT NOT NULL DEFAULT 'clip' CHECK (source IN ('clip', 'faces')),
  prompts    TEXT NOT NULL DEFAULT '[]',
  vectors    BLOB,
  threshold  REAL NOT NULL DEFAULT 0.6,
  enabled    INTEGER NOT NULL DEFAULT 1,
  position   INTEGER NOT NULL DEFAULT 0,
  created_at INTEGER NOT NULL
);

CREATE TABLE asset_categories (
  asset_id    TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  category_id TEXT NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
  score       REAL,
  source      TEXT NOT NULL CHECK (source IN ('auto', 'host')),
  -- 0 records that the host removed the category, so that reclassification does not add it again.
  active      INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY (asset_id, category_id)
) WITHOUT ROWID;
CREATE INDEX asset_categories_category ON asset_categories(category_id, active);

CREATE TABLE tags (
  id       TEXT PRIMARY KEY,
  event_id TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  name     TEXT NOT NULL COLLATE NOCASE,
  UNIQUE (event_id, name)
);
CREATE TABLE asset_tags (
  asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  tag_id   TEXT NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
  PRIMARY KEY (asset_id, tag_id)
) WITHOUT ROWID;
CREATE INDEX asset_tags_tag ON asset_tags(tag_id);

CREATE TABLE collections (
  id             TEXT PRIMARY KEY,
  event_id       TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  name           TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
  description    TEXT NOT NULL DEFAULT '',
  kind           TEXT NOT NULL CHECK (kind IN ('manual', 'smart')),
  rules          TEXT NOT NULL DEFAULT '{}',
  section        TEXT CHECK (section IN ('landscapes', 'wildlife', 'places')),
  visibility     TEXT NOT NULL DEFAULT 'private' CHECK (visibility IN ('private', 'shared', 'restricted')),
  auto_publish   INTEGER NOT NULL DEFAULT 0,
  cover_asset_id TEXT REFERENCES assets(id) ON DELETE SET NULL,
  position       INTEGER NOT NULL DEFAULT 0,
  created_at     INTEGER NOT NULL,
  updated_at     INTEGER NOT NULL
);
CREATE INDEX collections_event ON collections(event_id, position);

CREATE TABLE collection_assets (
  collection_id TEXT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
  asset_id      TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  -- Only 'approved' rows are ever visible to participants.
  state         TEXT NOT NULL CHECK (state IN ('suggested', 'approved', 'rejected')),
  source        TEXT NOT NULL CHECK (source IN ('host', 'rule')),
  added_at      INTEGER NOT NULL,
  PRIMARY KEY (collection_id, asset_id)
) WITHOUT ROWID;
CREATE INDEX collection_assets_asset ON collection_assets(asset_id);

CREATE TABLE collection_participants (
  collection_id  TEXT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
  participant_id TEXT NOT NULL REFERENCES participants(id) ON DELETE CASCADE,
  PRIMARY KEY (collection_id, participant_id)
) WITHOUT ROWID;

CREATE TABLE stacks (
  id       TEXT PRIMARY KEY,
  event_id TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  kind     TEXT NOT NULL CHECK (kind IN ('duplicate', 'burst')),
  resolved INTEGER NOT NULL DEFAULT 0,
  signature TEXT NOT NULL,
  UNIQUE (event_id, signature)
);
CREATE TABLE stack_assets (
  stack_id TEXT NOT NULL REFERENCES stacks(id) ON DELETE CASCADE,
  asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  best     INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (stack_id, asset_id)
) WITHOUT ROWID;
CREATE INDEX stack_assets_asset ON stack_assets(asset_id);

CREATE TABLE favorites (
  participant_id TEXT NOT NULL REFERENCES participants(id) ON DELETE CASCADE,
  asset_id       TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  created_at     INTEGER NOT NULL,
  PRIMARY KEY (participant_id, asset_id)
) WITHOUT ROWID;
CREATE INDEX favorites_asset ON favorites(asset_id);

-- Transfers ------------------------------------------------------------------------------------------

CREATE TABLE imports (
  id          TEXT PRIMARY KEY,
  event_id    TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  source      TEXT NOT NULL CHECK (source IN ('host', 'watch')),
  mode        TEXT NOT NULL CHECK (mode IN ('copy', 'reference')),
  paths       TEXT NOT NULL,
  state       TEXT NOT NULL DEFAULT 'queued' CHECK (state IN ('queued', 'running', 'done', 'failed', 'cancelled')),
  found       INTEGER NOT NULL DEFAULT 0,
  added       INTEGER NOT NULL DEFAULT 0,
  duplicates  INTEGER NOT NULL DEFAULT 0,
  skipped     INTEGER NOT NULL DEFAULT 0,
  failed      INTEGER NOT NULL DEFAULT 0,
  bytes       INTEGER NOT NULL DEFAULT 0,
  created_at  INTEGER NOT NULL,
  finished_at INTEGER
);
CREATE INDEX imports_event ON imports(event_id, created_at DESC);
CREATE TABLE import_issues (
  id        INTEGER PRIMARY KEY,
  import_id TEXT NOT NULL REFERENCES imports(id) ON DELETE CASCADE,
  path      TEXT NOT NULL,
  reason    TEXT NOT NULL
);
CREATE INDEX import_issues_import ON import_issues(import_id);

CREATE TABLE watched_folders (
  id           TEXT PRIMARY KEY,
  event_id     TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  path         TEXT NOT NULL,
  mode         TEXT NOT NULL CHECK (mode IN ('copy', 'reference')),
  enabled      INTEGER NOT NULL DEFAULT 1,
  available    INTEGER NOT NULL DEFAULT 1,
  last_scan_at INTEGER,
  created_at   INTEGER NOT NULL,
  UNIQUE (event_id, path)
);

CREATE TABLE uploads (
  id             TEXT PRIMARY KEY,
  event_id       TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  participant_id TEXT NOT NULL REFERENCES participants(id) ON DELETE CASCADE,
  filename       TEXT NOT NULL,
  size           INTEGER NOT NULL,
  received       INTEGER NOT NULL DEFAULT 0,
  last_modified  INTEGER,
  state          TEXT NOT NULL DEFAULT 'uploading'
                 CHECK (state IN ('uploading', 'checking', 'accepted', 'duplicate', 'failed', 'cancelled')),
  error          TEXT,
  asset_id       TEXT REFERENCES assets(id) ON DELETE SET NULL,
  created_at     INTEGER NOT NULL,
  updated_at     INTEGER NOT NULL
);
CREATE INDEX uploads_participant ON uploads(participant_id, created_at DESC);
CREATE INDEX uploads_open ON uploads(updated_at) WHERE state = 'uploading';

CREATE TABLE downloads (
  id             TEXT PRIMARY KEY,
  event_id       TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  -- NULL for exports requested by the host.
  participant_id TEXT REFERENCES participants(id) ON DELETE CASCADE,
  kind           TEXT NOT NULL CHECK (kind IN ('zip', 'clip')),
  variant        TEXT NOT NULL CHECK (variant IN ('original', 'optimized')),
  state          TEXT NOT NULL DEFAULT 'preparing' CHECK (state IN ('preparing', 'ready', 'failed', 'expired')),
  filename       TEXT NOT NULL,
  items          INTEGER NOT NULL DEFAULT 0,
  size           INTEGER,
  error          TEXT,
  created_at     INTEGER NOT NULL,
  expires_at     INTEGER
);
CREATE INDEX downloads_participant ON downloads(participant_id, created_at DESC);
CREATE TABLE download_assets (
  download_id TEXT NOT NULL REFERENCES downloads(id) ON DELETE CASCADE,
  asset_id    TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  PRIMARY KEY (download_id, asset_id)
) WITHOUT ROWID;

-- Operations -----------------------------------------------------------------------------------------

CREATE TABLE jobs (
  id          INTEGER PRIMARY KEY,
  event_id    TEXT REFERENCES events(id) ON DELETE CASCADE,
  asset_id    TEXT REFERENCES assets(id) ON DELETE CASCADE,
  kind        TEXT NOT NULL,
  pool        TEXT NOT NULL,
  payload     TEXT NOT NULL DEFAULT '{}',
  dedupe_key  TEXT,
  state       TEXT NOT NULL DEFAULT 'queued'
              CHECK (state IN ('queued', 'running', 'paused', 'done', 'failed', 'cancelled')),
  priority    INTEGER NOT NULL DEFAULT 0,
  attempts    INTEGER NOT NULL DEFAULT 0,
  max_attempts INTEGER NOT NULL DEFAULT 3,
  progress    REAL,
  message     TEXT,
  error       TEXT,
  run_after   INTEGER NOT NULL DEFAULT 0,
  created_at  INTEGER NOT NULL,
  started_at  INTEGER,
  finished_at INTEGER
);
CREATE INDEX jobs_ready ON jobs(pool, priority DESC, id) WHERE state = 'queued';
CREATE INDEX jobs_state ON jobs(state, kind);
CREATE INDEX jobs_asset ON jobs(asset_id);
CREATE INDEX jobs_event ON jobs(event_id, state);
CREATE INDEX jobs_finished ON jobs(finished_at) WHERE finished_at IS NOT NULL;
-- Only one waiting job per key; a running one does not block its successor.
CREATE UNIQUE INDEX jobs_dedupe ON jobs(dedupe_key) WHERE dedupe_key IS NOT NULL AND state IN ('queued', 'paused');

CREATE TABLE audit_log (
  id         INTEGER PRIMARY KEY,
  at         INTEGER NOT NULL,
  -- Not a foreign key: the record of a deletion must outlive the deleted event.
  event_id   TEXT,
  event_name TEXT,
  actor      TEXT NOT NULL CHECK (actor IN ('host', 'participant', 'system')),
  actor_id   TEXT,
  actor_name TEXT,
  action     TEXT NOT NULL,
  sensitive  INTEGER NOT NULL DEFAULT 0,
  detail     TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX audit_log_at ON audit_log(at DESC);
CREATE INDEX audit_log_event ON audit_log(event_id, at DESC);
