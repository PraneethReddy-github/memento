export interface EventCard {
  name: string;
  description: string;
  theme: string;
  location: string;
  start_date: string | null;
  end_date: string | null;
  has_cover: boolean;
}

export interface Notice {
  version: string;
  general: string[];
  faces: string[];
  host_notice: string;
  contact: string;
  sha256: string;
}

export type Invitation =
  | { kind: "device"; name: string; event: EventCard }
  | {
      kind: "event" | "individual";
      name: string;
      needs_pin: boolean;
      needs_approval: boolean;
      expires_at: number | null;
      face_matching: boolean;
      event: EventCard;
      notice: Notice;
    };

export interface Reference {
  id: string;
  source: "camera" | "upload";
  quality: number | null;
  created_at: number;
  has_image: 0 | 1;
}

export interface Me {
  id: string;
  name: string;
  status: "pending" | "active" | "blocked";
  registration: "undecided" | "face" | "manual";
  match_state: "none" | "waiting" | "review" | "linked" | "no_match";
  face_consent: boolean;
  references: Reference[];
  csrf: string;
  event: EventCard;
  notice: Notice;
  features: {
    face_matching: boolean;
    contributions: boolean;
    contribution_approval: boolean;
    max_file_bytes: number;
    quota_bytes: number;
    downloads: boolean;
    original_downloads: boolean;
    strip_metadata: boolean;
    video_interval_ms: number;
  };
}

export interface Item {
  id: string;
  kind: "photo" | "video";
  name: string;
  size: number;
  captured_at: string;
  width: number | null;
  height: number | null;
  duration_ms: number | null;
  color: string | null;
  approval: "approved" | "pending" | "rejected";
  favorite: 0 | 1;
}

export interface ItemDetail extends Item {
  contributor_name: string | null;
  camera_model: string | null;
  city: string | null;
  country: string | null;
  personal: boolean;
  appearances: { start_ms: number; end_ms: number }[];
}

export interface Overview {
  items: number;
  videos: number;
  bytes: number;
  sections: { key: string; title: string; items: number }[];
  collections: {
    id: string;
    name: string;
    description: string;
    section: string | null;
    items: number;
    cover: string;
  }[];
  categories: { id: string; name: string; items: number }[];
}

export interface Download {
  id: string;
  kind: "zip" | "clip";
  variant: "original" | "optimized";
  state: "preparing" | "ready" | "failed";
  filename: string;
  items: number;
  size: number | null;
  error: string | null;
  created_at: number;
  expires_at: number;
  progress: number;
}

export interface Upload {
  id: string;
  filename: string;
  size: number;
  received: number;
  state: "uploading" | "checking" | "accepted" | "duplicate" | "failed" | "cancelled";
  error: string | null;
  created_at: number;
  approval: "approved" | "pending" | "rejected" | null;
}
