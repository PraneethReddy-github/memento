# Memento

_Bringing shared experiences and personal memories together, effortlessly._

Memento turns your own computer into a private gallery for an event. You add the photos and videos, Memento sorts them
on your computer, and everyone you invite opens their own gallery in the browser. Guests install nothing, and nothing is
uploaded to a cloud service.

- **Your computer is the server.** It runs in one container on Linux, Windows, macOS or a home server.
- **You decide what is shared.** A guest sees nothing until you share a collection or confirm who they are.
- **Faces are matched only with consent**, on your computer, and every guest can take the consent back.
- **It works across networks.** In the same Wi-Fi, or from anywhere through an encrypted tunnel, with a fixed
  address if you like.

## Start

You need [Docker](https://docs.docker.com/get-started/get-docker/) and about 3 GB for the program, plus space for your
photos.

```sh
git clone https://github.com/PraneethReddy-github/memento.git
cd memento
docker compose up -d --build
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
