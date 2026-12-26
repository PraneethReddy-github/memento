# Installation

## Requirements

|                 | Minimum                                                                       | Comfortable                                                               |
| --------------- | ----------------------------------------------------------------------------- | ------------------------------------------------------------------------- |
| Computer        | 64-bit, 4 cores, 4 GB of memory                                               | A laptop from recent years with 8 GB                                      |
| Program         | Docker with Compose (Docker Desktop on Windows and macOS)                     |                                                                           |
| Disk            | 3 GB for the program and its build files, up to 650 MB for recognition models | Twice the size of your photos and videos, if you back up to the same disk |
| Browser for you | Current Chrome, Edge, Firefox or Safari                                       | A window at least 1,000 pixels wide                                       |

Memento uses the processor only. A graphics card is not needed and not used in the container.

### Laptop or Raspberry Pi?

A laptop is the better main server. Showing galleries is easy work for both, but importing is not. In the container,
limited to 4 cores and 3 GB, a 12-megapixel photo took about 1.4 seconds of processor time for reading, previews, faces
and categories, and one second of 1080p HEVC video about one second. Memory stayed below 1.4 GB.

A Raspberry Pi 4 has enough memory for this with 4 GB, but its processor reaches roughly
[300 points in Geekbench 6](https://www.raspberrypi.com/news/benchmarking-raspberry-pi-5/) on one core, several times
less than a current laptop. We estimate 3 to 5 seconds per photo, so an hour or more for 1,000 photos, and video
conversion slower than real time. This is an estimate, not a measurement: Memento has not been run on a Pi yet. All parts
are available for its processor.

A Pi can still be useful as a gallery that is always on: import on the laptop, create a backup, and restore it on the Pi.
Previews are made again there, which takes a while but needs no recognition. Use a 64-bit system and an SSD instead of a
memory card.

## Start and set up

```sh
mkdir memento && cd memento && mkdir photos backups
curl -LO https://github.com/PraneethReddy-github/memento/releases/latest/download/compose.yaml
docker compose up -d
docker compose logs memento
```

This downloads the finished image of the latest release. To build it yourself instead, clone the repository and run
`docker compose up -d --build` in it.

Open the link from the log. The code in it makes sure that only the person who runs the container can choose the
password. The code changes with every start until a password is set.

The password also locks the key for face data. **Nobody can reset it.** If you forget it, start with an empty library and
restore a backup, which has its own passphrase.

The recognition models are optional and are downloaded in the third setup step. Without internet access, put the files
into `photos/models` and choose **Add from a folder**.

## Podman instead of Docker

Podman without root rights needs one more line in `compose.yaml`, below `image:`. Without it, Memento cannot write into
the folder `backups`.

```yaml
userns_mode: "keep-id:uid=1000,gid=1000"
```

The commands stay the same if `docker compose` uses Podman, for which `systemctl --user enable --now podman.socket` has to
run once. Podman does not start the container again after a restart of the computer; use `docker compose up -d`.

## Adding photos

- **From the device in front of you:** drop files or folders into the window, or use **Add photos**. Interrupted
  transfers continue when you choose the same files again.
- **From a folder on the server:** put files into the folder `photos` next to `compose.yaml` and choose **Folder on the
  server**. Memento can read this folder but not change it. To share another folder or a drive, add a line under
  `volumes` in `compose.yaml`, for example `- /media/camera:/photos/camera:ro`, and start again.

With **Leave in place**, photos from such a folder are not copied. The folder then has to stay available.

## After a restart of the computer

The container starts by itself when Docker starts. Galleries stay closed until you open `http://localhost:8480`, sign in
and start sharing. This is on purpose: without your password, a stolen computer does not give away face data.

On Windows and macOS, switch on **Start Docker Desktop when you sign in** in its settings. While you share, switch off
sleep mode in the energy settings of the computer and keep the lid of a laptop open.

## Updates

Create a backup first. Then change the version behind `image:` in `compose.yaml` to the one you want from the
[list of releases](https://github.com/PraneethReddy-github/memento/releases), and start again:

```sh
docker compose up -d
```

If you build Memento yourself, use `git pull` and `docker compose up -d --build`. Your data stays in the Docker volume
`library` either way.

## Backup and restore

**Settings › Backup** writes one encrypted file into the folder `backups` next to `compose.yaml`. Copy it to another
drive. The event database, access details, face data and reference photos in it are encrypted with your passphrase. **The
original photos and videos in it are not encrypted.**

To move to another computer, install Memento there, copy the file into its `backups` folder and choose **Restore**.
Everything that was there before is kept in a folder `before-restore-…` in the volume.

## Opening your own pages from another device

By default only the computer itself can open port 8480. To use another device in your network, for example when Memento
runs on a home server without a screen:

1. In `compose.yaml`, change `127.0.0.1:8480:8480` to `8480:8480`.
2. Add the address of the server below `image: memento`:

   ```yaml
   environment:
     MEMENTO_HOST_NAMES: 192.168.1.20
   ```

3. Start again. The log shows `https://192.168.1.20:8480` and a certificate fingerprint. The browser warns once, because
   the server made the certificate itself. Compare the fingerprint before you accept it.

Never forward port 8480 in your router. Guests do not need it.

## Removal

`docker compose down` stops Memento and keeps your data. `docker compose down --volumes` also **deletes the whole
library**, including all photos that were copied into it.
