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

## License

[MIT](LICENSE)
