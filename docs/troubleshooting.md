# Troubleshooting

`docker compose logs memento` shows what happened last. The detailed log is under **Settings › About › Open logs**.

## Starting and signing in

| Problem                                                      | What helps                                                                                                                                            |
| ------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| “port is already allocated”                                  | Another program uses 8480 or 8420. Change the first number of the line in `compose.yaml`; for 8420 see [Another port](networking.md#another-port).    |
| The setup link says the code is not correct                  | The code changes with every start. Take the newest from `docker compose logs memento`.                                                                |
| The password is forgotten                                    | It cannot be reset. `docker compose down --volumes` **deletes the library**; then start again and restore a backup.                                   |
| “Open Memento under the address it was set up for”           | Use `http://localhost:8480`, or add the name to `MEMENTO_HOST_NAMES`, see [Installation](installation.md#opening-your-own-pages-from-another-device). |
| “This data folder belongs to a library whose key is missing” | The file `secure/master.json` in the volume was deleted. Restore it or a backup.                                                                      |

## Guests cannot open the link

1. Is sharing on? After a restart of the computer it is off until you sign in and start it.
2. Is the computer awake? A closed lid usually means sleep.
3. **Sharing and hosting › Connection check** tests every step and says which one fails.
4. Same Wi-Fi: compare the address in the link with the current address of the computer, and allow port 8420 in the
   firewall.
5. Tailscale: a new address can take a while until every network knows it. Try mobile data as well as Wi-Fi. If Memento asks
   you to sign in again, the key of the device has expired; see [Networking](networking.md#tailscale).
6. Firebase address: **Connection check** shows where it leads. After changing `firebase.json`, deploy again.
7. Internet: a temporary address changes with every start, so send a new link.
8. The live camera needs HTTPS. Guests can still take a photo with their camera app and choose it.

## Importing

| Problem                                          | What helps                                                                                                        |
| ------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------- |
| A folder is missing under “Folder on the server” | Only folders in `compose.yaml` are visible. Add a line and start again.                                           |
| “This folder cannot be read”                     | The container runs as user 1000. Allow this user, or everyone, to read the folder.                                |
| Backups cannot be written                        | Allow user 1000 to write to `backups`: `sudo chown 1000 backups`.                                                 |
| Files are listed as failed                       | **Processing queue › Failed** shows the reason. Damaged files stay in the library, marked, and are never changed. |
| It takes long                                    | Recognition is the slowest part. Switch off what you do not need under **Settings › Processing**.                 |

## No space left

Memento stops new imports before the disk is full. On Windows and macOS, Docker Desktop has its own limit under
**Settings › Resources**. `docker system df` shows what uses space. Do not use `docker system prune --volumes`: it can
delete the library while Memento is stopped.
