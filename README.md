# Kokoro Reader

A free, local, open-source alternative to Speechify: a Chrome extension that reads text aloud (especially long AI chat responses) using the [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) TTS model running on your own GPU.

> 🚧 Work in progress. Full documentation is coming.

## Run the server

```bash
./server/kokoro.sh setup-venv   # one-time install
./server/kokoro.sh start        # http://127.0.0.1:8880/web/
./server/kokoro.sh stop         # frees the port and GPU memory
```

Full instructions (venv or Docker, new machines, troubleshooting): [docs/server-guide.md](docs/server-guide.md)

## Install the Chrome extension

1. Start the server (above).
2. Open `chrome://extensions` and turn on **Developer mode** (top right).
3. Click **Load unpacked** and choose the `extension/` folder.
4. Reload any tabs that were already open.

Then select text and press **Alt+R**, right-click → **Read with Kokoro**, or click the purple 🔊 button in the corner of any page. With nothing selected, it reads the whole page.

## Development

```bash
npm test     # unit tests for the text cleaner and chunker (Node 20+)
```

## License

[MIT](LICENSE)
