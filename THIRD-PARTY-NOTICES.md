# Software and data used by Memento

Memento builds on the following work. The container image contains the complete licence texts of all packages at
`/app/NOTICES.txt`; the app shows them under Settings, About, Licences.

| Part                                    | Licence                                               | How it is used                                                                                                             |
| --------------------------------------- | ----------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| FFmpeg                                  | LGPL-2.1-or-later and GPL-2.0-or-later (Debian build) | Separate program for video. Installed from Debian while the image is built; its texts are in `/usr/share/doc`.             |
| YuNet face detector (OpenCV Zoo)        | MIT                                                   | Downloaded when you install the pack “faces”                                                                               |
| SFace face recognition (OpenCV Zoo)     | Apache-2.0                                            | Downloaded when you install the pack “faces”                                                                               |
| CLIP ViT-B/32 (OpenAI), ONNX conversion | MIT                                                   | Downloaded when you install the packs “scenes” and “search”                                                                |
| cloudflared (Cloudflare)                | Apache-2.0                                            | Separate program. Downloaded only when you install the tunnel                                                              |
| Tailscale                               | BSD-3-Clause                                          | Separate programs, taken from the official image while the image is built. They run only while you share through Tailscale |
| GeoNames city list                      | CC BY 4.0, © GeoNames                                 | Place names, offline                                                                                                       |
| Natural Earth outlines                  | Public domain                                         | Offline map                                                                                                                |
| OpenStreetMap tiles                     | ODbL, © OpenStreetMap contributors                    | Only when you switch on the online map                                                                                     |
| Hanken Grotesk, Bricolage Grotesque     | SIL Open Font License 1.1                             | Fonts of both websites                                                                                                     |
