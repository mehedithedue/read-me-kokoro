# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- Repository scaffold: license, README, changelog, .gitignore.
- `server/scripts/check-gpu.sh` to verify Docker GPU access.
- Docker Compose files for the Kokoro-FastAPI server (GPU and CPU, pinned to v0.10.0, localhost-only) and `server/.env.example`.
- `server/kokoro.sh`: one script to start, stop, check and tail the server, in Docker or venv (no Docker) mode. `stop` frees the port and GPU memory.
- `docs/server-guide.md`: how to set up, run and stop the server.
- `docs/architecture.md`: architecture and internals, with measured resource use and the audio format decision (raw PCM streaming).
- Chrome extension (MV3): floating player on every page, Alt+R, right-click "Read with Kokoro", popup with server status, voice and speed. Streams raw PCM and plays it gaplessly with the Web Audio API.
- `extension/lib/textCleaner.js` and `chunker.js` with `node:test` unit tests (`npm test`).

### Changed
- `kokoro.sh stop` also deletes leftover audio temp files created by the built-in web player.
