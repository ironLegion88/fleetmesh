# Testbed setup and matched inference

Use the same Tiny model manifest and original JPEGs for Pi-local inference and the Jetson unary gRPC path. The physical CPU smoke passed on the isolated Tenda switch before profiling. The [commissioning record](checkpoint-1/implementation-and-evaluation-plan.md#testbed-commissioning-record) records the run and remaining testbed checks.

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

### Jetson accelerator environment (verified 2026-11-27)

Run `week1-jetson-accel-3fea0df-20261126T212015Z` established CUDA execution on the Jetson (JetPack 7.2.2, Jetson Linux 39.2.2, Python 3.12.3, NV Power Mode 25W, unchanged). The board image shipped the driver stack only. The NVIDIA Jetson apt repository was already configured, so `sudo apt-get install --no-install-recommends cuda-libraries-13-2 libcudnn9-cuda-13` added 19 packages (CUDA 13.2, cuDNN 9.20; 1.66 GB download) over the Wi-Fi management link. TensorRT 11.4 is available from the same repository but its runtime alone is 2.4 GB, which would exceed the approved download budget, and the PyPI wheel carries no TensorRT provider, so it was not tried.

The accelerator uses a separate venv next to the pinned CPU venv (which was left unchanged, same freeze digest before and after). It holds the CPU venv's pinned packages plus `onnxruntime-gpu==1.32.0`, installed with `pip --no-deps --require-hashes` from the PyPI wheel `onnxruntime_gpu-1.32.0-cp312-cp312-manylinux_2_34_aarch64.whl` (sha256 `44c135429a1a24a5b7fa417dc0164164c34aadc1c6c03273a5b918a1339530f2`, matching the PyPI digest). Version 1.31.1 from the same index loads but fails on Orin with `cudaErrorNoKernelImageForDevice` (no sm_87 kernel image), so wheel choice must be proven by running a model, not by the provider list. The CPU baseline used 1.22.0, so CPU versus CUDA comparisons also differ in ONNX Runtime version. The owner approved this pin set on 2026-11-27 (onnxruntime-gpu 1.32.0 and the 19 apt packages; TensorRT deferred to the time-permitting extensions). The cross-provider smoke tolerance is 1e-3 on confidence and normalized coordinates and applies to Pi CPU versus Jetson CUDA comparisons only; same-provider checks keep exact agreement. TF32 is on (`use_tf32=1`, the ONNX Runtime CUDA default). The Jetson helper for load and paired trials runs CUDA first with the CPU provider listed second, and the Jetson stays in 25 W power mode. Run `week1-smoke-xprov-c0c22b3-20261126T214407Z` applied this tolerance: Pi CPU local and Pi-origin remote to the CUDA helper matched on COCO `139` (16 detections) and `308391` (valid empty result), with maximum differences of 3.38e-4 in confidence and 1.18e-4 in coordinates. The helper session reported CUDA only and answered only the Pi (a Pi-only allow rule with a drop for other sources on the helper port). To roll back, purge the 19 packages listed in the run directory and delete the accelerator venv. The Jetson CPU path does not depend on them.

Choose a Jetson accelerator wheel based on the actual software and Python ABI. Record its origin, SHA-256, build options if locally built, and loaded native libraries. Install one ONNX Runtime distribution per virtual environment because the CPU and accelerator wheels share the `onnxruntime` import. Start with Pi CPU to establish the CPU path. A Jetson CPU smoke can establish interoperability while the accelerator environment is being prepared. [ONNX Runtime Jetson build guide](https://onnxruntime.ai/docs/build/eps.html) · [CUDA compatibility requirements](https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html)

Run the install command from the repository root. The package build maps `src/` to `fleetmesh` and generates the Python bindings from `src/inference.proto` using the pinned build tools. The installed package includes the generated bindings and pinned manifests. It provides `python -m fleetmesh` and `python -m fleetmesh.profiling`. To prepare a wheel for transfer to a board, run `python -m pip wheel --no-deps --wheel-dir dist .` and install that wheel after the board's dependencies.

For local development, use `python -m pip install --no-deps --editable . --config-settings editable_mode=strict` in place of the regular install. The strict mode uses a link tree under `build/` to keep package discovery working from the checkout and its parent. Keep that link tree while using the editable environment, and reinstall after changing the proto or adding a source file.

## Name the boards and verify SSH access

The Pi reports `fleetmesh-pi`. The Jetson's static name is `fleetmesh-jetson`, verified with `hostnamectl --static` and `getent hosts`. For a replacement Jetson with a default hostname, apply the name from its console or an existing SSH session by IP. Keep DHCP in place until the separate network cutover. Review `/etc/hosts` and update a stale local hostname entry if one exists. If local resolution is absent, add `127.0.1.1 fleetmesh-jetson`. Preserve the existing `localhost` and IPv6 loopback entries. Verify the static name, its local resolution and the SSH fingerprint before updating workstation aliases. [systemd hostnamectl](https://www.freedesktop.org/software/systemd/man/247/hostnamectl.html)

```sh
hostnamectl status
cat /etc/hostname
cat /etc/hosts
# Only for a replacement Jetson that still has a default hostname
sudo hostnamectl --static set-hostname fleetmesh-jetson
# After reviewing the local hostname entry in /etc/hosts
hostnamectl --static status
getent hosts "$(hostnamectl --static status)"
sudo ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

Use SSH aliases on the management workstation so an address change requires updating one entry in `~/.ssh/config`. Replace the placeholder account and address on each alias with the approved management path. Compare the fingerprint shown by SSH with the actual board's console readback before accepting a first connection. Investigate a changed key through the console before editing `known_hosts`. [OpenSSH client configuration](https://man.openbsd.org/ssh_config)

```sshconfig
Host fleetmesh-pi
    HostName PI_MANAGEMENT_ADDRESS
    User PI_MANAGEMENT_USER
    HostKeyAlias fleetmesh-pi
    StrictHostKeyChecking ask

Host fleetmesh-jetson
    HostName JETSON_MANAGEMENT_ADDRESS
    User JETSON_MANAGEMENT_USER
    HostKeyAlias fleetmesh-jetson
    StrictHostKeyChecking ask
```

After an approved reboot, repeat the console hostname and address readbacks and open a fresh session with each alias. Confirm each remote static hostname from the workstation.

```sh
ssh fleetmesh-pi hostnamectl --static status
ssh fleetmesh-jetson hostnamectl --static status
```

## Commission isolated wired Ethernet

Use the management path for SSH, installation and diagnostics. Run the first matched static IPv4 smoke on the isolated Tenda switch. Use direct isolated Ethernet for primary profiling after verifying that independent management stays reachable through the cutover. The Pi test adapter is `eth0` and the Jetson test adapter is `enP8p1s0`. In run `week1-tenda-c0c22b3-20261126T181830Z`, both adapters used the `fleetmesh-tenda` profile with no gateway or DNS and selected their Ethernet addresses for peer traffic. Both links negotiated 100 Mb/s full duplex with MTU 1500. Both boards remained reachable through a separate management link. The Tenda profiles are active with autoconnect disabled, and `Wired connection 1` remains available on each board for DHCP rollback. The direct profiles remain staged. Tenda persistence and post-reboot readbacks are pending. Keep the exact DHCP leases, static addresses, subnet and port in the local deployment evidence.

1. Capture current connections, address and route information on both boards. Reserve a conflict-free test subnet and static pair after reviewing the Tenda DHCP lease pool. Confirm the selected physical link and the available rollback path before each cutover.
2. Verify the staged measurement profile before activation. On a fresh setup, create a separate profile with autoconnect disabled. Use a manual address and prefix, with no gateway, DNS servers or default route on the measurement interface. Keep automatic DNS/route handling confined to the management profile. Use NetworkManager only on interfaces that it manages. For a different renderer, apply the same settings through its persistent configuration and inspect the resulting profile before activating it.
3. During the approved cutover, use the console or independent management path to switch one interface at a time. Keep each management session reachable after its cutover, then test the static peer route when both boards have switched. Reactivate the recorded DHCP profile if the cutover fails. After both peers pass the readbacks, configure the approved measurement profile to win autoconnect on that adapter and repeat the readbacks after reboot.

The following is a NetworkManager staging and cutover example. Set `TEST_IF`, `TEST_IP`, `PREFIX`, `TEST_PROFILE` and `PEER_TEST_IP` per board. For an existing profile, go straight to the profile readback. [NetworkManager connection settings](https://networkmanager.dev/docs/api/latest/nm-settings-nmcli.html)

```sh
ip -br link
ip -br address
ip route show
systemctl is-active NetworkManager systemd-networkd
# Query NetworkManager on an interface it manages.
nmcli device status
nmcli -f NAME,TYPE,DEVICE,AUTOCONNECT connection show

# Create only if absent and keep the DHCP profile active for recovery.
sudo nmcli connection add type ethernet ifname "$TEST_IF" con-name "$TEST_PROFILE" \
  connection.autoconnect no ipv4.method manual ipv4.addresses "$TEST_IP/$PREFIX" \
  ipv4.never-default yes ipv4.ignore-auto-dns yes ipv6.method disabled
nmcli -f connection.autoconnect,ipv4.method,ipv4.addresses,ipv4.gateway,ipv4.dns,ipv4.never-default,ipv6.method \
  connection show "$TEST_PROFILE"

# From the console at the approved cutover. Set DHCP_PROFILE to the saved profile name.
sudo nmcli connection up "$TEST_PROFILE" ifname "$TEST_IF"
# Recovery command if the cutover fails
# sudo nmcli connection up "$DHCP_PROFILE" ifname "$TEST_IF"
# After both peers pass the readbacks. Set TEST_PRIORITY above the DHCP profile's priority.
# sudo nmcli connection modify "$TEST_PROFILE" connection.autoconnect yes connection.autoconnect-priority "$TEST_PRIORITY"
```

After the approved activation and again after reboot, run the unforced peer-route lookup on both boards. Check `dev` and `src` for the test interface and static source address. This verifies the route and source selected for a connection such as gRPC that leaves the source unbound. Check that the default route (if any) uses the management interface and that DNS settings on the test interface are empty. Keep the readbacks and reachability checks with the run evidence. On a NetworkManager host, use `nmcli device show` to verify the active profile and effective DNS. Check the link speed and counters with `ethtool` and `ip -s link`.

```sh
ip -4 address show dev "$TEST_IF"
ip -4 route get "$PEER_TEST_IP"
ip -4 route get "$PEER_TEST_IP" from "$TEST_IP"
ip -4 route show default
ip -6 route show default
nmcli -f GENERAL.CONNECTION,IP4.GATEWAY,IP4.DNS,IP6.GATEWAY,IP6.DNS device show "$TEST_IF"
ping -I "$TEST_IF" -c 3 "$PEER_TEST_IP"
```

### Restrict helper and clock traffic

Express the following IPv4 rules in the active Jetson firewall after approval. The example uses `iptables` and shows the live rule order for a firewall that uses it. Keep the Pi allow rule ahead of the drop rule for the helper listener. Supply the chosen `PI_IP`, `JETSON_IP`, `JETSON_IF` and helper `PORT`.

```sh
# Jetson console, before starting the helper
sudo iptables -I INPUT 1 -p tcp -d "$JETSON_IP" --dport "$PORT" -j DROP
sudo iptables -I INPUT 1 -i "$JETSON_IF" -p tcp -s "$PI_IP" -d "$JETSON_IP" --dport "$PORT" -j ACCEPT

# Only for the proposed isolated Jetson clock source, after approval
sudo iptables -I INPUT 1 -p udp -d "$JETSON_IP" --dport 123 -j DROP
sudo iptables -I INPUT 1 -i "$JETSON_IF" -p udp -s "$PI_IP" -d "$JETSON_IP" --dport 123 -j ACCEPT
sudo iptables -S INPUT
sudo ss -lntup
```

Persist approved rules through the installed firewall manager and verify them and the bound sockets after reboot. Traffic to the helper address and TCP port must come from the Pi over the dedicated interface. The gRPC server binds to the exact Jetson IPv4 address and independently checks the client IPv4 address. The service-layer peer check returns a bare gRPC `PERMISSION_DENIED` for a different peer. Application request and inference failures use the structured wire status details. The service uses plaintext gRPC on this isolated link. The proposed UDP rule pair is needed only when chrony serves the Pi from the Jetson's test address. See the [clock research procedure](performance-profiling.md#establish-and-verify-clock-alignment) before that choice is made.

## Verify artifacts

Run these commands from the repository root. `artifacts/` and `runs/` are local ignored directories. An offline deploy can copy the verified files in `artifacts/` to both boards. The same commands verify existing files and fail if a digest differs.

```sh
# Pi
python -m fleetmesh fetch --model tiny --model nano --dataset manifests/coco-val2017-smoke.json
# Jetson
python -m fleetmesh fetch --model tiny --dataset manifests/coco-val2017-smoke.json
```

The linked upstream release predates GitHub's asset digest metadata. Its API reports Tiny at 20,219,662 bytes and Nano at 3,659,407 bytes. The staged board weights came from the immutable mirror listed in each manifest after the initial upstream transfer reset. The workstation provenance run `upstream-asset-verification/official-20261126` downloaded both official GitHub release files into a clean directory. Both downloads matched the pinned SHA-256 digests and were byte-for-byte identical to the mirror files used to stage the boards. Use the default fetch with a clean artifact root to check the official downloads against the pins. The explicit fallback command uses the pinned mirror and verifies the same digests. Record which source was used. [Official release assets](https://github.com/Megvii-BaseDetection/YOLOX/releases/expanded_assets/0.1.1rc0) · [Immutable release demo](https://github.com/Megvii-BaseDetection/YOLOX/tree/6ddff4824372906469a7fae2dc3206c7aa4bbaee/demo/ONNXRuntime)

```sh
python -m fleetmesh --root artifacts/upstream-verification fetch --model tiny --model nano
python -m fleetmesh fetch --model tiny --model nano --model-mirror --dataset manifests/coco-val2017-smoke.json
```

The dataset manifest pins the original COCO JPEGs and the SHA-256 of the official train/val annotation ZIP and its `instances_val2017.json` member. The HTTPS S3 URL addresses COCO's download bucket and keeps certificate verification enabled. The same workstation provenance run verified the official 252,907,541-byte ZIP and its validation annotation member against the manifest. The member also matched the annotation in the bootstrap archive used to stage both boards. A workstation Tiny run selected the first valid empty result from the ordered seeded scan recorded in the manifest. COCO ID 139 provides a nonempty result. The manifest is for smoke only. Calibration and held-out experiment selections require their own manifests. [COCO downloads](https://cocodataset.org/#download)

## Run the matched smoke

> **Revision note.** The `helper` and `remote` commands below describe the Week 1 helper at revision `c0c22b3` (the board-bootstrap revision) and apply only to it. The Week 2 helper requires `--run-id` and `--closed-runs-file`, reads its limits from a profile (`--config`), and traces different events. `remote` now requires `--run-id`, which must equal the helper's. `docs/runtime-acceptance.md` supersedes these commands for the Week 2 helper, and the matched smoke at the Week 2 revision needs an owner-approved profile first.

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

On runtime revision `c0c22b324581349939a582fdcd4633b3a19901fe`, the Tenda CPU smoke returned 16 detections for COCO `139` and a valid empty result for `308391` on both paths. Scores and normalized coordinates matched exactly. The Jetson listened only on its assigned Ethernet address for the helper port. A controlled connection from the laptop increased the scoped drop counter, and both Pi requests executed on the helper through the Pi-only allow rule. The helper drained, its socket closed, and the temporary rules were removed. Clock qualification and CPU profiling are recorded elsewhere. Accelerator verification is recorded below.

## Prove which providers actually executed

Run the separate provider probe with the same model, provider arguments in the same order, and thread settings as each measured session. Run on the Pi for Tiny and Nano and on the Jetson for Tiny. Retain the JSONL summary and the full ONNX Runtime profile file it names. Configured providers and executed node providers are both recorded. CPU node entries on an accelerator run indicate actual CPU work. Record the provider breakdown and any initialization error along with the board environment. The probe's traced run is for provider evidence.

```sh
python -m fleetmesh provider-probe --site "$BOARD_ROLE" --revision "$REV" --model "$MODEL" --dataset "$SMOKE" \
  --provider "$ACTIVE_PROVIDER" --intra-op-threads "$THREADS" --max-jpeg-bytes "$MAX_JPEG_BYTES" \
  --max-pixels "$MAX_PIXELS" --warmup "$PROBE_WARMUP" --ort-profile "runs/ort-$BOARD_ROLE-$MODEL" \
  > "runs/ort-$BOARD_ROLE-$MODEL.jsonl"
```

Keep board and link configuration, artifact retrieval output, provider profiles, smoke evidence, and the commit ID together under the run ID. Use the [performance profiling guide](performance-profiling.md) after the physical smoke passes. Numeric smoke settings are separate from policy and experiment settings, which require profiling evidence and owner approval before freeze.

On the Jetson, `provider-probe` with `--provider CUDAExecutionProvider --provider CPUExecutionProvider` and onnxruntime-gpu 1.32.0 reported configured, session and available providers CUDA then CPU, and the raw ONNX Runtime profile held 792 node events on `CUDAExecutionProvider` and none on CPU (smoke image 139) and 2178 CUDA and no CPU events in each profiled warm configuration. No node fell back. On the two pinned smoke images the CUDA path returned 16 detections for COCO `139` and a valid empty result for `308391`, as the CPU path does. It matched one to one by class and box, but not bit for bit: the maximum confidence difference was 3.4e-4 and the maximum normalized coordinate difference 1.2e-4, with two near-tied detections (scores within 0.0003) ranked in the other order. ONNX Runtime's CUDA provider enables TF32 by default (`use_tf32=1`), which likely explains the difference. These exceed the exact `0` tolerance of the CPU-to-CPU smoke, and the specification names no cross-provider tolerance, so a tolerance for accelerator runs is an owner decision (see the commissioning record).
