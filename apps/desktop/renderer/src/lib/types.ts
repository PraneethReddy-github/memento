/** Shapes of the host API (backend/memento/api/admin.py). SQLite booleans arrive as 0 or 1. */
type Flag = 0 | 1 | boolean;

export interface Policy {
  face_matching: boolean;
  link_policy: "host" | "invited";
  media_policy: "auto" | "review";
  match_threshold: number;
  review_threshold: number;
  grouping_threshold: number;
  protect_opted_out: boolean;
  auto_publish: boolean;
  contributions: boolean;
  contribution_approval: boolean;
  max_file_mb: number;
  participant_quota_mb: number;
  downloads: boolean;
  original_downloads: boolean;
  strip_metadata: boolean;
  access_expires_at: number | null;
  biometric_days: number | null;
  keep_reference_images: boolean;
  host_notice: string;
  contact: string;
}

export interface MemEvent {
  id: string;
  name: string;
  description: string;
  theme: string;
  location: string;
  start_date: string | null;
  end_date: string | null;
  status: "active" | "archived";
  cover_asset_id: string | null;
  jobs_paused: Flag;
  created_at: number;
  policy: Policy;
  photos: number;
  videos: number;
  bytes: number;
  participants: number;
  waiting_participants: number;
  open_jobs: number;
}

export interface EventDetails {
  storage: { managed: number; referenced: number; cache: number; downloads: number };
  cover_suggestions: string[];
  biometrics_due: number | null;
  biometrics_purged_at: number | null;
  faces: number;
}

export type AssetView =
  | "library"
  | "trash"
  | "contributions"
  | "pending"
  | "problems"
  | "excluded"
  | "blurry"
  | "featured"
  | "best"
  | "unclassified"
  | "any";

export interface AssetFilter {
  event_id?: string | undefined;
  view?: AssetView | undefined;
  kind?: "photo" | "video" | undefined;
  category_id?: string | undefined;
  collection_id?: string | undefined;
  collection_state?: "approved" | "suggested" | "rejected" | undefined;
  cluster_id?: string | undefined;
  participant_id?: string | undefined;
  participant_state?: "approved" | "pending" | "rejected" | undefined;
  contributor_id?: string | undefined;
  tag_id?: string | undefined;
  date_from?: string | undefined;
  date_to?: string | undefined;
  country?: string | undefined;
  city?: string | undefined;
  people?: "none" | "any" | "group" | undefined;
  text?: string | undefined;
  bounds?: number[] | undefined;
  sort?: "captured" | "captured_asc" | "added" | "name" | "size" | "quality" | undefined;
}

export interface Asset {
  id: string;
  event_id: string;
  kind: "photo" | "video";
  original_name: string;
  mime: string;
  size: number;
  captured_at: string;
  added_at: number;
  width: number | null;
  height: number | null;
  duration_ms: number | null;
  color: string | null;
  status: "pending" | "ready" | "error";
  error: string | null;
  missing: Flag;
  source: "host" | "contribution";
  contributor_name: string | null;
  approval: "approved" | "pending" | "rejected";
  excluded: Flag;
  privacy_hold: 0 | 1 | 2;
  hold_override: Flag;
  featured: Flag;
  face_count: number | null;
  quality: number | null;
  trashed_at: number | null;
  similarity?: number;
}

export interface Face {
  id: string;
  cluster_id: string | null;
  x: number;
  y: number;
  w: number;
  h: number;
  quality: number;
  similarity: number | null;
  assigned_by: "auto" | "host";
  ignored: Flag;
  frame_ms: number | null;
  cluster_state: PersonState | null;
  participant_id: string | null;
  participant_name: string | null;
}

export interface AssetDetail extends Asset {
  captured_source: string;
  sharpness: number | null;
  blurry: boolean;
  favorites: number;
  file: { storage: "managed" | "referenced"; path: string; source_path: string | null; last_checked_at: number | null };
  metadata: {
    camera_make: string | null;
    camera_model: string | null;
    lens: string | null;
    iso: number | null;
    aperture: number | null;
    exposure: string | number | null;
    focal_length: number | null;
    latitude: number | null;
    longitude: number | null;
    city: string | null;
    region: string | null;
    country: string | null;
    video_codec: string | null;
    audio_codec: string | null;
    frame_rate: number | null;
  } | null;
  categories: { id: string; name: string; score: number; source: "auto" | "host" }[];
  tags: { id: string; name: string }[];
  collections: { id: string; name: string; visibility: Collection["visibility"]; state: "approved" | "suggested" }[];
  faces: Face[];
  participants: { id: string; display_name: string; source: string; state: string; similarity: number | null }[];
  appearances: { start_ms: number; end_ms: number; samples: number; cluster_id: string | null; face_id: string }[];
  /** Participants who can see the item right now. */
  audience: { id: string; display_name: string }[];
  stack: { id: string; kind: Stack["kind"]; best: Flag; count: number } | null;
}

export interface Stack {
  id: string;
  kind: "duplicate" | "burst";
  event_id: string;
  assets: (Asset & { sharpness: number | null; best: Flag })[];
}

export type PersonState = "anonymous" | "hidden" | "opted_out";

export interface Person {
  id: string;
  event_id: string;
  state: PersonState;
  cover_face_id: string | null;
  face_count: number;
  asset_count: number;
  cohesion: number | null;
  participant_id: string | null;
  participant_name: string | null;
  link_similarity: number | null;
  proposals: number;
}

export interface FaceItem {
  id: string;
  asset_id: string;
  similarity: number | null;
  quality: number;
  frame_ms: number | null;
  assigned_by: string;
  captured_at: string;
}

export interface MergeSuggestion {
  a: { id: string; cover_face_id: string | null; asset_count: number };
  b: { id: string; cover_face_id: string | null; asset_count: number };
  similarity: number;
}

export interface Review {
  links: {
    participant_id: string;
    cluster_id: string;
    similarity: number;
    display_name: string;
    event_id: string;
    event_name: string;
    cover_face_id: string | null;
    asset_count: number;
    face_count: number;
    invitation_kind: "event" | "individual" | null;
    owner_name: string | null;
    reference_id: string | null;
  }[];
  items: {
    participant_id: string;
    display_name: string;
    event_id: string;
    event_name: string;
    items: number;
  }[];
}

export interface Participant {
  id: string;
  event_id: string;
  display_name: string;
  status: "active" | "pending" | "blocked";
  registration: "undecided" | "face" | "manual";
  match_state: "none" | "waiting" | "review" | "linked" | "no_match";
  note: string;
  created_at: number;
  last_seen_at: number | null;
  expires_at: number | null;
  event_name: string;
  invitation_kind: "event" | "individual" | null;
  invitation_label: string | null;
  personal_items: number;
  pending_items: number;
  contributed: number;
  devices: number;
  cover_face_id: string | null;
  face_consent: Flag | null;
}

export interface ParticipantDetail extends Participant {
  links: {
    cluster_id: string;
    similarity: number | null;
    state: "pending" | "approved" | "rejected";
    decided_by: string | null;
    cover_face_id: string | null;
    asset_count: number;
    face_count: number;
  }[];
  consents: {
    purpose: string;
    granted: Flag;
    notice_version: string;
    created_at: number;
    withdrawn_at: number | null;
  }[];
  references: { id: string; source: string; quality: number; created_at: number; has_image: Flag }[];
  sessions: { id: string; user_agent: string; created_at: number; last_seen_at: number }[];
}

export interface Invitation {
  id: string;
  event_id: string;
  kind: "event" | "individual";
  label: string;
  participant_id: string | null;
  require_approval: Flag;
  max_uses: number | null;
  uses: number;
  expires_at: number | null;
  created_at: number;
  has_pin: boolean;
  state: "active" | "expired" | "used" | "revoked";
  url: string | null;
}

export interface Category {
  id: string;
  key: string | null;
  name: string;
  builtin: Flag;
  source: string;
  prompts: string[];
  threshold: number;
  enabled: Flag;
  items: number;
}

export interface Rules {
  categories?: string[];
  people?: "none" | "any" | "group" | null;
  kind?: "photo" | "video" | null;
  country?: string | null;
  city?: string | null;
  date_from?: string | null;
  date_to?: string | null;
  tag?: string | null;
  min_quality?: number | null;
  featured?: boolean | null;
  query?: string | null;
}

export interface Collection {
  id: string;
  event_id: string;
  name: string;
  description: string;
  kind: "manual" | "smart";
  rules: Rules | null;
  section: string | null;
  visibility: "private" | "shared" | "restricted";
  auto_publish: Flag;
  cover_asset_id: string | null;
  event_name: string;
  approved: number;
  suggested: number;
  cover: string | null;
  participants: string[];
}

export interface JobKind {
  kind: string;
  label: string;
  pool: string;
  queued: number;
  running: number;
  paused: number;
  failed: number;
  done: number;
  per_minute: number;
  eta_seconds: number | null;
}

export interface JobSummary {
  paused: boolean;
  waiting: number;
  running: number;
  failed: number;
  done: number;
  eta_seconds: number | null;
  kinds: JobKind[];
}

export interface Job {
  id: number;
  kind: string;
  state: "queued" | "running" | "paused" | "failed" | "done" | "cancelled";
  priority: number;
  attempts: number;
  max_attempts: number;
  message: string | null;
  error: string | null;
  created_at: number;
  started_at: number | null;
  finished_at: number | null;
  event_id: string | null;
  asset_id: string | null;
  event_name: string | null;
  asset_name: string | null;
  progress: number | null;
}

export interface Import {
  id: string;
  event_id: string;
  event_name: string;
  source: "host" | "watch";
  mode: "copy" | "reference";
  paths: string[];
  state: "queued" | "running" | "done" | "failed" | "cancelled";
  found: number;
  added: number;
  duplicates: number;
  skipped: number;
  failed: number;
  bytes: number;
  created_at: number;
  finished_at: number | null;
  issues: number;
}

export interface Watch {
  id: string;
  event_id: string;
  path: string;
  mode: "copy" | "reference";
  created_at: number;
  last_scan_at: number | null;
  available: Flag;
}

export interface Volume {
  path: string;
  name: string;
  camera: boolean;
  total: number;
  used: number;
}

export interface Hosting {
  running: boolean;
  mode: "lan" | "tunnel" | "custom";
  url: string | null;
  ready: boolean;
  started_at: number | null;
  error: string | null;
  restart_required: boolean;
  certificate_fingerprint: string | null;
  addresses: { address: string; interface: string; private: boolean; virtual: boolean; default: boolean }[];
  tunnel: {
    installed: boolean;
    can_install: boolean;
    version: string;
    state: string;
    url: string | null;
    error: string | null;
    /** Something to do on the website of the provider before the tunnel can open */
    action: { text: string; url: string } | null;
    log: string[];
  };
  has_tailscale: boolean;
  has_tunnel_token: boolean;
  traffic: {
    requests: number;
    streams: number;
    people: number;
    people_ids: string[];
    bytes_per_second: number;
    bytes_total: number;
  };
}

export interface Diagnosis {
  key: string;
  title: string;
  state: "ok" | "info" | "error" | "idle";
  detail: string;
}

export interface Settings {
  setup_complete: boolean;
  paused: boolean;
  appearance: {
    theme: "system" | "light" | "dark";
    accent: "safelight" | "amber" | "moss" | "teal" | "cobalt" | "plum" | "graphite";
    reduce_motion: boolean;
  };
  library: { path: string | null; default_mode: "copy" | "reference" };
  processing: {
    cpu_workers: number;
    analysis_threads: number;
    cpu_percent: number;
    memory_mb: number;
    low_priority: boolean;
    hardware_acceleration: boolean;
    faces: boolean;
    scenes: boolean;
    videos: boolean;
    similar: boolean;
    places: boolean;
    video_interval_ms: number;
    proxy_policy: "needed" | "always" | "never";
    proxy_edge: number;
  };
  hosting: {
    mode: "lan" | "tunnel" | "custom";
    port: number;
    lan_address: string | null;
    lan_https: boolean;
    tunnel: "quick" | "named" | "tailscale";
    tunnel_hostname: string | null;
    link_address: string | null;
    custom_url: string | null;
    custom_bind_all: boolean;
    trusted_proxies: string[];
    bandwidth_mbps: number;
    max_connections: number;
    keep_awake: boolean;
  };
  privacy: { session_days: number; audit_days: number; online_map: boolean; map_tiles_url: string };
}

export interface ModelPack {
  key: "faces" | "scenes" | "search";
  title: string;
  purpose: string;
  size: number;
  installed: boolean;
  files: {
    name: string;
    title: string;
    size: number;
    license: string;
    source: string;
    installed: boolean;
    damaged: boolean;
  }[];
  job: {
    id: number;
    state: Job["state"];
    progress: number | null;
    error: string | null;
    message: string | null;
  } | null;
}

export interface AuditEntry {
  id: number;
  at: number;
  event_id: string | null;
  event_name: string | null;
  actor: "host" | "participant" | "system";
  actor_name: string | null;
  action: string;
  sensitive: Flag;
  detail: Record<string, unknown>;
}

export interface Overview {
  assets: { photos: number; videos: number; ready: number; errors: number; missing: number; waiting_uploads: number };
  participants: { active: number; pending: number };
  clusters: number;
  review: { links: number; suggestions: number };
  storage: { managed: number; referenced: number; previews: number; models: number; free: number };
  jobs: JobSummary;
  hosting: { running: boolean; mode: Hosting["mode"]; url: string | null; ready: boolean; traffic: Hosting["traffic"] };
  activity: AuditEntry[];
}

export interface Status {
  version: string;
  data_folder: string;
  library_folder: string;
  key_protection: "password" | "keychain" | "file";
  restored: boolean;
  ffmpeg: string | null;
  ffprobe: string | null;
  free_bytes: number;
  library_free_bytes: number;
  setup_complete: boolean;
  last_backup: { at?: number; path?: string } | null;
}

export interface Capabilities {
  providers: string[];
  video_encoders: string[];
  ffmpeg: string | null;
  ffprobe: string | null;
  onnxruntime: string;
}

export interface Facets {
  categories: { id: string; name: string; count: number }[];
  places: { country: string; city: string | null; count: number }[];
  tags: { id: string; name: string; count: number }[];
  views: Record<
    "library" | "pending" | "contributions" | "problems" | "excluded" | "featured" | "blurry" | "trash",
    number
  >;
}
