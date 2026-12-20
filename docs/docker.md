# Running mscbox in Docker

The container runs the same service as the desktop app, headless — point any
browser at it. Useful for servers/NAS boxes or if you'd rather not install
Python on the host.

## Build

```bash
docker build -t mscbox .
```

(Installs `mscbox[app,ml]` from PyPI including CUDA-enabled torch — expect a
several-GB image. That's what makes GPU training/generation possible.)

## Run

```bash
docker run --rm -it -p 127.0.0.1:8765:8765 \
  -v mscbox-data:/data \
  -v "/path/to/your/music:/music:ro" \
  mscbox
```

Then open http://localhost:8765 and use **Load folder** → `/music` (the path
*inside the container*) to scan your library.

> **Note on network exposure:** the API has no authentication — anyone who can reach the port can
> browse your library, run training jobs and delete files. The example above publishes to
> `127.0.0.1` only (this machine). If you need access from other devices, either use
> `-p 8765:8765` on a trusted network, or put it behind a reverse proxy / SSH tunnel with auth.

- `-v mscbox-data:/data` keeps your library manifest, prepared clips, adapters
  and generated audio between runs (drop it for a throwaway session).
- Mount any number of music folders read-only; enter their in-container paths
  in the UI.

## GPU (recommended)

Install the [nvidia-container-toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html), then add:

```bash
docker run --rm -it --gpus all -p 127.0.0.1:8765:8765 \
  -v mscbox-data:/data -v "/path/to/music:/music:ro" mscbox
```

Without `--gpus all` everything still works on CPU — training and generation
are just considerably slower. Verify GPU visibility with:

```bash
docker run --rm --gpus all mscbox python -c "import torch; print(torch.cuda.is_available())"
```

## Notes

- The container serves on `0.0.0.0:8765`; only publish the port if you trust
  your network — there's no auth layer.
- First generation downloads the MusicGen base model into `/data` (a few GB),
  cached for later runs.