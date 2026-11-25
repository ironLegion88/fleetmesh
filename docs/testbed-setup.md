# Testbed setup and matched inference

Use the same Tiny model manifest and original JPEGs for Pi-local inference and the Jetson unary gRPC path. This smoke run checks the two paths before profiling. Both physical boards and the final board-specific settings are pending.

## Prepare the boards

1. Install a 64-bit Raspberry Pi OS image on the Raspberry Pi 5 8 GB and image the Jetson Orin Nano 8 GB Developer Kit using the firmware and installation path for the chosen JetPack release. For a factory-fresh Jetson, check the firmware and boot-media requirements before flashing. Record the exact images, versions and digests. [Raspberry Pi Imager](https://www.raspberrypi.com/documentation/computers/imager.html) · [Jetson getting started](https://developer.nvidia.com/embedded/learn/getting-started-jetson) · [JetPack downloads](https://developer.nvidia.com/embedded/jetpack/downloads)
2. Transfer the same implementation checkout or Git bundle to both hosts. Use Python 3.10 through 3.13 on 64-bit systems and install `python3-venv` through the board's package manager if needed. Keep each environment isolated.
3. Record OS, kernel, Python, installed wheels and environment on each board. On Jetson, additionally record JetPack, L4T, CUDA, cuDNN, TensorRT if applicable, and the current power mode. Keep the same provider build and options for each board's smoke, provider probe and following measurements.

```sh
uname -a
cat /etc/os-release
python3 --version
python3 -m venv .venv
. .venv/bin/activate
# Pi CPU smoke and optional Jetson CPU bring-up
python -m pip install --only-binary=:all: -r requirements-cpu.txt
# For a separate Jetson accelerator environment, install requirements.txt and the single
# verified ONNX Runtime wheel for the observed JetPack/CUDA/cuDNN/Python combination.
# python -m pip install --only-binary=:all: -r requirements.txt
# sha256sum "$JETSON_ORT_WHEEL"
# python -m pip install "$JETSON_ORT_WHEEL"
python -m pip install --no-deps .
python -m pip check
mkdir -p runs
python -m pip freeze > runs/python-environment.txt
# Jetson, where available
# cat /etc/nv_tegra_release
# dpkg-query -W 'nvidia-l4t-*' 'nvidia-jetpack' 'cuda-*' 'libcudnn*' 'libnvinfer*'
# nvcc --version
# sudo nvpmodel -q
```

Choose a Jetson accelerator wheel based on the actual software and Python ABI. Record its origin, SHA-256, build options if locally built, and loaded native libraries. Install one ONNX Runtime distribution per virtual environment because the CPU and accelerator wheels share the `onnxruntime` import. Start with Pi CPU to establish the CPU path. A Jetson CPU smoke can establish interoperability while the accelerator environment is being prepared. [ONNX Runtime Jetson build guide](https://onnxruntime.ai/docs/build/eps.html) · [CUDA compatibility requirements](https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html)

Run the install command from the repository root. The package build maps `src/` to `fleetmesh` and generates the Python bindings from `src/inference.proto` using the pinned build tools. The installed package includes the generated bindings and pinned manifests. It provides `python -m fleetmesh` and `python -m fleetmesh.profiling`. To prepare a wheel for transfer to a board, run `python -m pip wheel --no-deps --wheel-dir dist .` and install that wheel after the board's dependencies.

For local development, use `python -m pip install --no-deps --editable . --config-settings editable_mode=strict` in place of the regular install. The strict mode uses a link tree under `build/` to keep package discovery working from the checkout and its parent. Keep that link tree while using the editable environment, and reinstall after changing the proto or adding a source file.

## Isolate wired Ethernet

Use one direct cable or dedicated switch and a dedicated static IPv4 subnet, with no default route added to the test interface. Supply `PI_IF`, `JETSON_IF`, `PI_IP`, `JETSON_IP`, `PREFIX` and `PORT` for the observed interfaces and selected deployment. These commands apply a transient configuration and are intended for the respective board consoles. On each board run `ip -br link` and retain `ip -br address`, `ip route` and `ethtool` output for the test interface if available.

```sh
# Pi console
sudo ip link set dev "$PI_IF" up
sudo ip address add "$PI_IP/$PREFIX" dev "$PI_IF"

# Jetson console, before starting the helper
sudo ip link set dev "$JETSON_IF" up
sudo ip address add "$JETSON_IP/$PREFIX" dev "$JETSON_IF"
sudo iptables -I INPUT 1 -p tcp -d "$JETSON_IP" --dport "$PORT" -j DROP
sudo iptables -I INPUT 1 -i "$JETSON_IF" -p tcp -s "$PI_IP" -d "$JETSON_IP" --dport "$PORT" -j ACCEPT
sudo iptables -S INPUT

# Back on Pi, after the Jetson address is assigned
ip route get "$JETSON_IP"
ping -I "$PI_IF" -c 3 "$JETSON_IP"
```

Run the firewall commands once per deployment, or express the same two ordered rules in the installed firewall. A packet reaching the helper address and port must come from the Pi address over the dedicated interface. The gRPC server binds to the exact Jetson IPv4 address and independently checks the client IPv4 address. This service-layer authorization check returns a bare gRPC `PERMISSION_DENIED` if a different peer reaches the handler. Application request and inference failures use the structured status details in the wire contract. Confirm the actual listening socket with `ss -lntp`. The service uses plaintext gRPC on this isolated link.

## Verify artifacts

Run these commands from the repository root. `artifacts/` and `runs/` are local ignored directories. An offline deploy can copy the verified files in `artifacts/` to both boards. The same commands verify existing files and fail if a digest differs.

```sh
# Pi
python -m fleetmesh fetch --model tiny --model nano --dataset manifests/coco-val2017-smoke.json
# Jetson
python -m fleetmesh fetch --model tiny --dataset manifests/coco-val2017-smoke.json
```

The linked upstream release predates GitHub's asset digest metadata. Its API reports Tiny at 20,219,662 bytes and Nano at 3,659,407 bytes. The workstation verified the SHA-256 of the same-size files retrieved from the immutable mirror listed in each manifest. The GitHub release binary redirect reset on this workstation, so byte equivalence to the upstream download remains to be confirmed. A successful default fetch on a clean artifact root verifies the upstream bytes against the pinned values. The explicit fallback command uses the pinned mirror and verifies the same digest. Run it only when retrieving from the mirror, and record which source was used. [Official release assets](https://github.com/Megvii-BaseDetection/YOLOX/releases/expanded_assets/0.1.1rc0) · [Immutable release demo](https://github.com/Megvii-BaseDetection/YOLOX/tree/6ddff4824372906469a7fae2dc3206c7aa4bbaee/demo/ONNXRuntime)

```sh
python -m fleetmesh --root artifacts/upstream-verification fetch --model tiny --model nano
python -m fleetmesh fetch --model tiny --model nano --model-mirror --dataset manifests/coco-val2017-smoke.json
```

The dataset manifest pins the original COCO JPEGs and the SHA-256 of the official train/val annotation ZIP and its `instances_val2017.json` member. The HTTPS S3 URL addresses COCO's download bucket and keeps certificate verification enabled. A workstation Tiny run selected the first valid empty result from the ordered seeded scan recorded in the manifest. COCO ID 139 provides a nonempty result. The manifest is for smoke only. Calibration and held-out experiment selections require their own manifests. [COCO downloads](https://cocodataset.org/#download)

## Run the matched smoke

Set the byte and pixel limits above the verified smoke inputs on both boards. Supply the smoke-only timeout, worker count, ORT thread count, and comparison tolerances explicitly. Record the values and any board-specific provider option choices in the deployment notes. Each traced invocation retains its arguments, exact revision, settings and artifact digests. For an ordered provider list, pass `--provider` once per provider in priority order. Use the same provider argument order and thread settings for the corresponding probe. Use `--site workstation` for loopback checks.

```sh
REV=$(git rev-parse HEAD)
SMOKE=manifests/coco-val2017-smoke.json

# On Pi
python -m fleetmesh local --site pi --revision "$REV" --model tiny --dataset "$SMOKE" \
  --provider CPUExecutionProvider --intra-op-threads "$PI_THREADS" \
  --max-jpeg-bytes "$MAX_JPEG_BYTES" --max-pixels "$MAX_PIXELS" > runs/pi-local.jsonl

# On Jetson, keep this process running until the remote run finishes
python -m fleetmesh helper --site jetson --revision "$REV" --bind "$JETSON_IP" --port "$PORT" \
  --pi-ip "$PI_IP" --provider "$JETSON_PROVIDER" --intra-op-threads "$JETSON_THREADS" \
  --max-jpeg-bytes "$MAX_JPEG_BYTES" --max-pixels "$MAX_PIXELS" --workers "$SMOKE_WORKERS" > runs/jetson-helper.jsonl

# On Pi, after the Jetson process writes its helper_ready event
python -m fleetmesh remote --site pi --revision "$REV" --dataset "$SMOKE" --jetson-ip "$JETSON_IP" \
  --port "$PORT" --max-jpeg-bytes "$MAX_JPEG_BYTES" --timeout-ms "$SMOKE_TIMEOUT_MS" > runs/pi-remote.jsonl
python -m fleetmesh compare --dataset "$SMOKE" --local-trace runs/pi-local.jsonl --remote-trace runs/pi-remote.jsonl \
  --score-atol "$SMOKE_SCORE_ATOL" --coordinate-atol "$SMOKE_COORDINATE_ATOL" > runs/smoke-matches.jsonl
```

Success requires both original JPEG digests and the model manifest digest to match, both routes to validate, and one-to-one detection agreement within the recorded smoke tolerances. The empty reply must be a valid gRPC `OK` result with an empty detection list. Join each remote result with the helper event by run ID, request ID and attempt number. Helper timestamps use its monotonic clock. Use elapsed intervals for the separate hosts. The Week 1 endpoint runs first attempts only. The policy runtime, deduplication, scheduling and application cutoff semantics are subsequent work.

## Prove which providers actually executed

Run the separate provider probe with the same model, provider arguments in the same order, and thread settings as each measured session. Run on the Pi for Tiny and Nano and on the Jetson for Tiny. Retain the JSONL summary and the full ONNX Runtime profile file it names. Configured providers and executed node providers are both recorded. CPU node entries on an accelerator run indicate actual CPU work. Record the provider breakdown and any initialization error along with the board environment. The probe's traced run is for provider evidence.

```sh
python -m fleetmesh provider-probe --site "$BOARD_ROLE" --revision "$REV" --model "$MODEL" --dataset "$SMOKE" \
  --provider "$ACTIVE_PROVIDER" --intra-op-threads "$THREADS" --max-jpeg-bytes "$MAX_JPEG_BYTES" \
  --max-pixels "$MAX_PIXELS" --warmup "$PROBE_WARMUP" --ort-profile "runs/ort-$BOARD_ROLE-$MODEL" \
  > "runs/ort-$BOARD_ROLE-$MODEL.jsonl"
```

Keep board and link configuration, artifact retrieval output, provider profiles, smoke evidence, and the commit ID together under the run ID. Use the [performance profiling guide](performance-profiling.md) after the physical smoke passes. Numeric smoke settings are separate from policy and experiment settings, which require profiling evidence and owner approval before freeze.
