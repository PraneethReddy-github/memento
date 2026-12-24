# Security and privacy

This document describes what Memento does. It is not legal advice, and nobody has audited Memento or certified that it
fulfils a law such as the GDPR. Face data is specially protected in many countries: ask people before you use it.

## What is encrypted

| Data                                                     | On the disk                              | In a backup               |
| -------------------------------------------------------- | ---------------------------------------- | ------------------------- |
| Face profiles, cut-out faces, reference photos of guests | Encrypted, with a separate key per event | Encrypted                 |
| Invitation links, tunnel token                           | Encrypted                                | Encrypted, token left out |
| Names, dates, places, decisions                          | **Not encrypted**                        | Encrypted                 |
| Photos and videos, previews                              | **Not encrypted**                        | **Not encrypted**         |

To protect the photos themselves if the computer is lost, switch on the disk encryption of your system: BitLocker on
Windows, FileVault on macOS, LUKS on Linux.

### Methods

- **Data:** ChaCha20-Poly1305 with 256-bit keys. It detects every change, and each piece of data is bound to its place.
  It is considered as strong as AES-256-GCM, and is also fast on processors without AES instructions, such as the one in
  the Raspberry Pi 4.
- **Password:** Argon2id with 256 MB of memory per attempt makes a key that opens the master key. The password itself is
  stored nowhere.
- **Keys:** a random master key opens a random key for each event. Deleting an event deletes its key, which makes
  forgotten copies unreadable.
- **On the way:** TLS through the tunnel, your proxy or a certificate made by the computer. With Tailscale it reaches from
  the browser of the guest to your computer; Cloudflare and other proxies end it on their servers. In the plain Wi-Fi mode there
  is no encryption on the way, and the app says so.

RSA is not used. It is made for signatures and exchanging keys, not for encrypting data, and here nothing would gain
from it.

## Who can see what

- **Before you sign in,** the master key is locked and the guest server does not run.
- **Guests need an invitation.** It can have a PIN, an end date, a limit and your approval. The secret of a link stands
  behind the `#`, which browsers do not send to servers.
- **A face is never a key.** A selfie only creates a suggestion that you confirm. Uploading a photo of someone else opens
  nothing.
- **Every request is checked** for the person, the event and the single picture, including previews, video, downloads and
  archives. Items that are not allowed look the same as items that do not exist.
- **Events are separate.** People, face data and permissions are never compared between events.
- **Shared automatically is nothing,** unless you switch it on for the event and for the collection.

## Consent

Face matching is off for each new event. When you switch it on, every guest reads a notice, decides for themselves and
can use the gallery without it. Taking the consent back deletes face data and everything it made visible. Photos you
assigned by hand stay visible. Face data is deleted 90 days after the event by default.

## The container

It runs as an ordinary user without special rights, with a read-only program folder. It sees only its own volume and the
two folders in `compose.yaml`. Your pages answer only on the computer itself.

Memento contains no analytics and sends no usage data. It contacts the internet only when you install models or the
tunnel, share through the tunnel, or switch on the online map.

## Known limits

- Whoever controls the computer while Memento is unlocked can read everything.
- Guests can keep what they were allowed to see. Withdrawing access does not delete copies.
- The answer “already part of the event” tells an uploading guest that exactly this file exists.
- After a guest withdraws their consent, a new analysis that you start creates anonymous face data again while face
  matching is on for the event.
- With Tailscale, the key of the device “memento” is stored in the volume without encryption. If the computer is lost,
  remove the device in the Tailscale admin console.
- Tailscale manages the names and keys of its network, so you have to trust it not to redirect your address. Devices in
  your own Tailscale network cannot open your pages, but they reach the guest server directly and could avoid its limits
  against guessing PINs. Do not share the device “memento” with others there.
- Docker Desktop hides the addresses of devices. Limits against guessing then count all guests in the Wi-Fi together, so
  several wrong PINs block new entries with a PIN for some minutes.
- Recognition makes mistakes. See [Recognition models](models.md).

## Reporting a problem

Please do not describe security problems in a public issue. Use **Security › Report a vulnerability** of the repository
on GitHub, if the owner has switched it on, or write to the owner directly.
