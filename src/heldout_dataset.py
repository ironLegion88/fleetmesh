"""Verified fetch of the held-out JPEGs (task T2): `python -m fleetmesh.evaluation heldout-dataset ...`.

Reads only the approved held-out ID list (`heldout-ids.json`: `ids`, optionally `held_out_sha256`), looks each ID up in the
pinned COCO annotation file, fetches the JPEG from the official COCO 2017 validation source (`image_base_url` of the repo's
smoke manifest) into a new directory, and REFUSES (never drops) any image that fails the JPEG marker, the runtime profile's
JPEG size limit, its pixel limit or the annotation's width and height. Nothing is written to the manifest unless all
images pass. The manifest is COCO-format like `manifests/coco-val2017-smoke.json` (`artifacts.observations` accepts it);
its SHA-256 is the held-out dataset digest, recorded in `heldout-dataset-record.json` beside it.

No detector, viewer or scorer touches the images here: only the JPEG header is read for the dimensions. Images are used
for nothing before the run and never to tune anything. Private paths and digests stay under `runs/`.
"""

import hashlib
from io import BytesIO
import json
from pathlib import Path
import urllib.request

COCO_BASE_URL = "https://s3.amazonaws.com/images.cocodataset.org/"
ANNOTATION_PATH = "annotations/instances_val2017.json"
ANNOTATION_ARCHIVE = {"path": "annotations/annotations_trainval2017.zip",
                      "url": COCO_BASE_URL + "annotations/annotations_trainval2017.zip",
                      "sha256": "113a836d90195ee1f884e704da6304dfaaecff1f023f49b6ca93c4aaae470268"}
ANNOTATION_SHA256 = "e8c7f7908f1d7278341fae127d0da654f102f11bd7b21d8aeefa635b8c810b6f"


class HeldoutFetchError(Exception):
    """One or more images failed a check; `failures` lists every one (nothing is dropped, nothing is written)."""

    def __init__(self, failures):
        super().__init__(f"{len(failures)} held-out image(s) failed verification: " + "; ".join(failures[:5]))
        self.failures = failures


def check_image(data, *, max_bytes, max_pixels, width, height):
    """Problems with one JPEG (empty list means it passes): marker, size limit, pixel limit, annotated dimensions."""
    problems = []
    if not data.startswith(b"\xff\xd8"):
        return ["not a JPEG (missing SOI marker)"]
    if len(data) > max_bytes:
        problems.append(f"{len(data)} bytes exceeds the {max_bytes} byte limit")
    try:
        from PIL import Image
        with Image.open(BytesIO(data)) as image:
            size = image.size
            image.verify()
    except Exception as exc:                      # a truncated or malformed file
        return problems + [f"cannot be decoded: {type(exc).__name__}"]
    if size[0] * size[1] > max_pixels:
        problems.append(f"{size[0]}x{size[1]} exceeds {max_pixels} pixels")
    if size != (width, height):
        problems.append(f"decoded {size[0]}x{size[1]} differs from the annotation {width}x{height}")
    return problems


def fetch_bytes(url, opener=None):
    request = urllib.request.Request(url, headers={"User-Agent": "FleetMesh/1"})
    with (opener or urllib.request.urlopen)(request, timeout=60) as response:
        return response.read()


def build_dataset(ids_path, annotations_path, root, out, *, max_jpeg_bytes, max_pixels, base_url=COCO_BASE_URL,
                  expected_count=300, annotation_sha256=ANNOTATION_SHA256, opener=None, seed=None):
    """Fetch, verify and write the held-out manifest. Returns the record (digest, count, annotation digest, observations).
    `root` must be a new or empty directory for the images (or hold previously fetched copies, which are re-verified);
    `out` is the manifest path."""
    ids_doc = json.loads(Path(ids_path).read_text(encoding="utf-8"))
    ids = list(ids_doc["ids"])
    if len(ids) != expected_count or len(set(ids)) != len(ids):
        raise ValueError(f"expected {expected_count} distinct held-out IDs, found {len(ids)} ({len(set(ids))} distinct)")
    if ids_doc.get("held_out_sha256") and hashlib.sha256(json.dumps(ids).encode()).hexdigest() != ids_doc["held_out_sha256"]:
        raise ValueError("the held-out ID list does not match its recorded digest")
    annotation_bytes = Path(annotations_path).read_bytes()
    if hashlib.sha256(annotation_bytes).hexdigest() != annotation_sha256:
        raise ValueError("the annotation file is not the pinned instances_val2017.json")
    meta = {i["id"]: i for i in json.loads(annotation_bytes.decode("utf-8"))["images"]}
    unknown = [i for i in ids if i not in meta]
    if unknown:
        raise ValueError(f"IDs not in the annotation file: {unknown[:5]}")
    root = Path(root)
    entries, failures = [], []
    for image_id in ids:
        info = meta[image_id]
        rel = f"val2017/{info['file_name']}"
        path = root / rel
        try:
            data = path.read_bytes() if path.exists() else fetch_bytes(base_url + rel, opener)
        except Exception as exc:
            failures.append(f"{image_id}: fetch failed ({type(exc).__name__})")
            continue
        problems = check_image(data, max_bytes=max_jpeg_bytes, max_pixels=max_pixels, width=info["width"], height=info["height"])
        if problems:
            failures.append(f"{image_id}: " + ", ".join(problems))
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_bytes(data)
        entries.append({"id": image_id, "path": rel, "sha256": hashlib.sha256(data).hexdigest()})
    if failures:
        raise HeldoutFetchError(failures)
    manifest = {"dataset": "COCO 2017 validation", "split": "week3-heldout",
                "purpose": "Held-out policy comparison (E3, E4) requester images; never used to tune anything",
                "source": "https://cocodataset.org/#download", "seed": seed if seed is not None else ids_doc.get("held_out_seed"),
                "selection": "the held-out list of the approved split, in the split's ranked order",
                "image_base_url": base_url,
                "annotation": {"revision": "COCO 2017 instances_val2017 from official train/val archive",
                               "path": ANNOTATION_PATH, "sha256": annotation_sha256, "archive": ANNOTATION_ARCHIVE},
                "images": entries}
    text = json.dumps(manifest, indent=1, sort_keys=False) + "\n"
    Path(out).write_text(text, encoding="utf-8", newline="\n")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    record = {"sha256": digest, "count": len(entries), "annotation_sha256": annotation_sha256,
              "observations": [{"id": e["id"], "sha256": e["sha256"]} for e in entries]}
    Path(str(out) + ".record.json").write_text(json.dumps(record, indent=1), encoding="utf-8", newline="\n")
    return record
