# Development

You need Node.js 22 or newer, Python 3.12 or newer, [uv](https://docs.astral.sh/uv/) and FFmpeg.

```sh
npm install
cd backend && uv venv && uv pip install -e ".[dev]" && cd ..
npm run build:web
```

Run the server without Docker:

```sh
cd backend
MEMENTO_DATA=../data MEMENTO_WEB=../apps/desktop/dist/renderer MEMENTO_PORTAL=../apps/portal/dist \
  MEMENTO_FOLDERS=$PWD/../photos:$PWD/../backups .venv/bin/python -m memento.server
```

## Checks

| Command                                                     | What it checks                                                     |
| ----------------------------------------------------------- | ------------------------------------------------------------------ |
| `npm run typecheck`, `npm run lint`, `npm run format:check` | TypeScript                                                         |
| `npm test`                                                  | Units of the websites, including the contrast of all colour themes |
| `backend/.venv/bin/pytest backend/tests -n 4`               | Service: access, isolation, consent, import, queue, backup, server |
| `backend/.venv/bin/ruff check backend`, `mypy`              | Python                                                             |
| `npx playwright test portal server`                         | Both websites in a real browser, with accessibility checks         |
| `MEMENTO_IMAGE=memento npx playwright test server`          | The same story with the real container                             |
| `npm run build && npx playwright test desktop`              | The Electron app; under Linux without a screen with `xvfb-run -a`  |

Tests that need the recognition models are skipped unless `MEMENTO_TEST_MODELS` names a folder that contains them. All
test pictures are drawn by the tests.

## Building the image

`docker compose build` builds for your own processor. For a Raspberry Pi, build on the Pi itself or with
`docker buildx build --platform linux/arm64 .`.

Python packages are pinned with fingerprints in `backend/requirements.lock`. After changing `pyproject.toml`:

```sh
uv pip compile backend/pyproject.toml --universal --generate-hashes --python-version 3.13 -o backend/requirements.lock
```

## Desktop app

`npm run dev` starts the Electron app with the service from `backend/.venv`. It uses the same pages and adds native file
dialogs, the system keychain and keeping the computer awake. There are no installers for it.
