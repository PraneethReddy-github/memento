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

Guests in any network reach your computer through a [Cloudflare Tunnel](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/).
Your router needs no changes, and your home address stays hidden. Memento downloads the program `cloudflared` from
GitHub, checks it against a known fingerprint and runs it inside the container.

|                    | Temporary address                     | Permanent address                                |
| ------------------ | ------------------------------------- | ------------------------------------------------ |
| Cloudflare account | Not needed                            | Free account and a domain                        |
| Address            | Random, new after every start         | Stays the same, for example `photos.example.com` |
| Reliability        | For trying out, without any guarantee | Suitable for lasting use                         |

For a permanent address, create a tunnel in the Cloudflare dashboard, let its public hostname point to
`http://localhost:8420`, and paste the token into Memento.

Cloudflare ends the encryption on its servers and passes the traffic on through the tunnel. It could therefore
technically see what is transferred. If that is not acceptable, use the Wi-Fi mode or your own proxy.

Downloads are as fast as the **upload** speed of your internet connection. You can set a limit so that enough remains for
yourself.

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

## Updating cloudflared

Version and SHA-256 fingerprints are in `backend/memento/services/tunnel.py`. Take new values from the
[release page](https://github.com/cloudflare/cloudflared/releases), and check them against a file you downloaded
yourself.
