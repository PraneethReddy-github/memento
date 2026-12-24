"""The privacy notice participants see before they decide. Consent records store its version and digest."""

from __future__ import annotations

import hashlib
from typing import Any

from ..settings import EventPolicy

NOTICE_VERSION = "2026-1"


def build(event_name: str, policy: EventPolicy, *, relay: str | None = None) -> dict[str, Any]:
    """Plain-language notice assembled from what this event really does."""
    general = [
        f"“{event_name}” is hosted on the organiser’s own computer. Photos, videos and your details are stored "
        "there and not in a cloud service. There is no advertising or tracking.",
        "The organiser can see your display name, when you were last active, and your uploads.",
        "You can leave the event and delete your details at any time from your profile.",
    ]
    if relay == "Tailscale":
        general.insert(
            1,
            "The connection to that computer runs through Tailscale. The data is encrypted all the way to the computer, "
            "so Tailscale passes it on without being able to read it.",
        )
    if relay == "Cloudflare":
        general.insert(
            1,
            "The connection to that computer runs through Cloudflare. Cloudflare passes the data on and does not get a "
            "copy to keep, but it can technically read what passes through.",
        )
    if policy.contributions:
        general.append(
            "If you upload photos or videos, the organiser can view, share and keep them for this event."
        )
    faces = [
        "If you agree, the photo of your face is turned into a numeric face profile. It is compared only with faces "
        "found in this event’s photos and videos, on the organiser’s computer.",
        "The face profile is stored encrypted and is never sent to anyone, including other participants.",
        "The organiser may look at your reference photo to confirm that a match is right.",
        "Matching can miss photos or suggest wrong ones. Very short appearances in videos may not be found.",
        "You can withdraw at any time. Your reference photos and the face data linked to you are then erased.",
        "Face matching is optional. Without it the organiser can add photos to your gallery by hand.",
    ]
    if policy.biometric_days is not None:
        faces.append(
            f"All face data of the event is deleted automatically {policy.biometric_days} days after it ends."
        )
    if not policy.keep_reference_images:
        faces.append("Your reference photo is deleted as soon as the organiser has confirmed your match.")
    notice: dict[str, Any] = {
        "version": NOTICE_VERSION,
        "general": general,
        "faces": faces if policy.face_matching else [],
        "host_notice": policy.host_notice,
        "contact": policy.contact,
    }
    text = "\n".join([NOTICE_VERSION, *general, *notice["faces"], policy.host_notice, policy.contact])
    notice["sha256"] = hashlib.sha256(text.encode()).hexdigest()
    return notice
