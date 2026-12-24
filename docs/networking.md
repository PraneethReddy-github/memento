# Networking

Two addresses never mix:

| Port | Who                        | Reachable from                                          |
| ---- | -------------------------- | ------------------------------------------------------- |
| 8480 | You, with your password    | Only the computer itself, unless you change that        |
| 8420 | Your guests, by invitation | Your Wi-Fi, a tunnel or a proxy, and only while sharing |

The guest server does not contain your pages at all, so a mistake there cannot open them.

## Same Wi-Fi

Best during an event. Nothing leaves your network.

A container cannot see the address of the computer it runs on, so enter it once under **Sharing and hosting**. You find
it in the network settings of the computer, or with:

- Windows: `ipconfig`, line “IPv4 Address”
- macOS: `ipconfig getifaddr en0`
- Linux: `hostname -I`, the first address

Ask your router to always give the computer the same address. Otherwise links stop working when it changes.

If phones cannot open the link, allow port 8420 in the firewall of the computer and check that the Wi-Fi is not a guest
network that separates devices.

Without encryption, use only a Wi-Fi you trust. **Encrypt with a certificate made by this computer** protects against
others in the same Wi-Fi and allows the live camera, but each guest has to accept a browser warning.

## Internet (different networks)

Guests in any network reach your computer through a tunnel. Your router needs no changes, and your home address stays
hidden. Choose the kind under **Sharing and hosting › Internet**:

|                                   | Tailscale                                                  | Temporary address                     | Own domain at Cloudflare                         |
| --------------------------------- | ---------------------------------------------------------- | ------------------------------------- | ------------------------------------------------ |
| Account                           | Free                                                       | Not needed                            | Free, and a domain you pay for                   |
| Address                           | Stays the same, `https://memento.….ts.net`                 | Random, new after every start         | Stays the same, for example `photos.example.com` |
| Can the company read the traffic? | No, the encryption ends at your computer                   | Technically yes                       | Technically yes                                  |
| Limits                            | Tailscale limits the speed and does not publish the number | For trying out, without any guarantee |                                                  |

With a temporary address, guests have to join again after every start, because browsers tie their sign-in to the
address.

Downloads are as fast as the **upload** speed of your internet connection. You can set a limit so that enough remains for
yourself.

### Tailscale

1. Choose **Fixed address with Tailscale** and press **Start sharing**.
2. Press **Open Tailscale**, sign in or create an account, and connect the new device “memento”.
3. The first time, Memento shows a second request: allow [Funnel](https://tailscale.com/docs/features/tailscale-funnel) in
   your account. If a message says that HTTPS must be enabled, switch on **MagicDNS** and **HTTPS Certificates** on the
   DNS page of the Tailscale admin console.
4. Memento shows your address. The first time, it can take 10 minutes or longer until other networks know it, and the
   first page loads slowly while the certificate is made.

Then open the [list of your devices](https://login.tailscale.com/admin/machines) and choose **Disable key expiry** for
“memento”. Otherwise you have to sign in again
[after 180 days](https://tailscale.com/docs/features/access-control/key-expiry).

The address belongs to this installation. If you move to another computer, remove “memento” from the list of devices
before you start sharing there; the new one can then have the same name.

### A nicer address with Firebase

Firebase Hosting cannot pass traffic on to your computer, but it can forward visitors to it. Guests then open
`https://my-event.web.app` and arrive at your Tailscale address. You need Node.js and a free
[Firebase](https://console.firebase.google.com) project; one you already have can hold several sites.

1. Make a folder with these two files. Replace the site name and **both** addresses with your own.

   `public/index.html`

   ```html
   Memento
   ```

   `firebase.json`

   ```json
   {
     "hosting": {
       "site": "my-event",
       "public": "public",
       "redirects": [
         { "source": "/", "destination": "https://memento.example.ts.net/", "type": 302 },
         { "source": "/:path*", "destination": "https://memento.example.ts.net/:path", "type": 302 }
       ]
     }
   }
   ```

2. In that folder, with the ID of your Firebase project instead of `PROJECT`:

   ```sh
   npx firebase-tools login
   npx firebase-tools hosting:sites:create my-event --project PROJECT
   npx firebase-tools deploy --only hosting --project PROJECT
   ```

3. In Memento, enter `https://my-event.web.app` as **Address in invitations**. New links and QR codes use it, and
   **Connection check** tests whether it leads to your computer.

Google sees that somebody opens the link, but not the secret part of an invitation: it stands behind the `#`, which
browsers keep to themselves and carry over to the new address.

### Cloudflare

Memento downloads the program `cloudflared` from GitHub, checks it against a known fingerprint and runs it inside the
container. For your own domain, create a [tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/)
in the Cloudflare dashboard, let its public hostname point to `http://localhost:8420`, and paste the token into Memento.

Cloudflare ends the encryption on its servers and passes the traffic on through the tunnel. It could therefore
technically see what is transferred. If that is not acceptable, use Tailscale, the Wi-Fi mode or your own proxy.

## Own domain

For people who already run a reverse proxy with HTTPS. Pass requests on to port 8420 and forward the headers `Host`,
`X-Forwarded-For` and `X-Forwarded-Proto`. Enter the address from which the proxy reaches the container under **Trusted
proxies**. For a proxy on the same computer this is the gateway of the Docker network, shown by
`docker network inspect memento_default`.

With Caddy:

```
photos.example.com {
    reverse_proxy 127.0.0.1:8420
}
```

## Another port

Change both numbers of the line `8420:8420` in `compose.yaml` and the port under **Sharing and hosting** to the same
value.

## Updating Tailscale

The version is in the `Dockerfile`, with a fingerprint of the official image. Choose a new one from the
[list of images](https://hub.docker.com/r/tailscale/tailscale/tags), replace both, and build again.

## Updating cloudflared

Version and SHA-256 fingerprints are in `backend/memento/services/tunnel.py`. Take new values from the
[release page](https://github.com/cloudflare/cloudflared/releases), and check them against a file you downloaded
yourself.
