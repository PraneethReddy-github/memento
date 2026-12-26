<div align="center">
  <img src="apps/portal/public/icon-192.png" width="88" alt="" />
  <h1>Memento</h1>
  <p><strong>Bringing shared experiences and personal memories together, effortlessly.</strong></p>
  <p>
    <a href="https://github.com/PraneethReddy-github/memento/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/PraneethReddy-github/memento" /></a>
    <a href="https://github.com/PraneethReddy-github/memento/actions/workflows/check.yml"><img alt="Checks" src="https://github.com/PraneethReddy-github/memento/actions/workflows/check.yml/badge.svg?branch=main" /></a>
    <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue" /></a>
  </p>
</div>

Memento turns your own computer into a private gallery for an event. You add the photos and videos, Memento sorts them
on your computer, and everyone you invite opens their own gallery in the browser. Guests install nothing, and nothing is
uploaded to a cloud service.

![The media library, with the details of one photo and who can see it](docs/images/library.webp)

- **Your computer is the server.** It runs in one container on Linux, Windows, macOS or a home server.
- **You decide what is shared.** A guest sees nothing until you share a collection or confirm who they are.
- **Photos sort themselves.** Scenes such as mountains, food or sunsets are recognised on your computer and suggested for
  collections. Suggestions are never shared by themselves.
- **Faces are matched only with consent**, on your computer, and every guest can take the consent back.
- **It works across networks.** In the same Wi-Fi, or from anywhere through an encrypted tunnel, with a fixed
  address if you like.

## Screenshots

What your guests see on their phone:

| Join with a name                                                | Their own gallery                                                      | Every photo in full size                                           |
| --------------------------------------------------------------- | ---------------------------------------------------------------------- | ------------------------------------------------------------------ |
| ![The invitation page of an event](docs/images/guest-join.webp) | ![The gallery with shared collections](docs/images/guest-gallery.webp) | ![One photo with buttons to save it](docs/images/guest-photo.webp) |

What you see on your computer:

| Collections and suggestions                                        | Dark theme                                                            |
| ------------------------------------------------------------------ | --------------------------------------------------------------------- |
| ![Collections with suggested photos](docs/images/collections.webp) | ![The media library in the dark theme](docs/images/library-dark.webp) |

The event and the guests are made up. The photos come from [Unsplash](https://unsplash.com/license) through
[Lorem Picsum](https://picsum.photos).

## Start

You need [Docker](https://docs.docker.com/get-started/get-docker/) and about 3 GB for the program, plus space for your
photos.

```sh
mkdir memento && cd memento && mkdir photos backups
curl -LO https://github.com/PraneethReddy-github/memento/releases/latest/download/compose.yaml
docker compose up -d
docker compose logs memento
```

The last command shows a link such as `http://localhost:8480/#setup=…`. Open it on the same computer, choose a password,
and follow the three setup steps.

Then:

1. Create an event and drop your photos and videos into the window.
2. Put the best ones into a collection and choose who can see it.
3. Open **Sharing and hosting**, choose **Same Wi-Fi** or **Internet**, start sharing, and send the link or show the QR
   code.

Galleries can only be opened while the computer is on, awake and sharing. After a restart of the computer, sign in once
and start sharing again.

## Documentation

| Document                                   | Contents                                                             |
| ------------------------------------------ | -------------------------------------------------------------------- |
| [Installation](docs/installation.md)       | Requirements, updates, backups, access from other devices, removal   |
| [Networking](docs/networking.md)           | Wi-Fi, Tailscale, Firebase address, Cloudflare, own domain           |
| [Security and privacy](docs/security.md)   | What is encrypted, who can see what, consent, known limits           |
| [Recognition models](docs/models.md)       | Which models are used, their licences and how often they are wrong   |
| [Troubleshooting](docs/troubleshooting.md) | What to do when something does not work                              |
| [Architecture](docs/architecture.md)       | How the parts fit together                                           |
| [Development](docs/development.md)         | Running from source, tests, building the image and the desktop shell |

Memento is available under the [MIT License](LICENSE). Software from others keeps its own licence, listed in
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
