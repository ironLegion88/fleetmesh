"""Verify and retrieve content-addressed inference inputs."""

import hashlib
from importlib.resources import files
import json
from pathlib import Path
import shutil
import tempfile
import urllib.request
import zipfile

MANIFESTS = files("fleetmesh.manifests")


def file_digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def checked_file(path, expected):
    actual = file_digest(path)
    if actual != expected:
        raise ValueError(f"SHA-256 mismatch for {path}: {actual} (expected {expected})")
    return path


def load_manifest(path):
    raw = path.read_bytes()
    return json.loads(raw), hashlib.sha256(raw).digest()


def materialize(path, sha256, copy_to):
    if path.exists():
        return checked_file(path, sha256)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as scratch:
        temp = Path(scratch) / path.name
        with temp.open("wb") as stream:
            copy_to(stream)
        checked_file(temp, sha256)
        temp.replace(path)
    return path


def download(path, sha256, url):
    def copy_to(stream):
        request = urllib.request.Request(url, headers={"User-Agent": "FleetMesh/1"})
        with urllib.request.urlopen(request, timeout=60) as response:
            shutil.copyfileobj(response, stream)

    return materialize(path, sha256, copy_to)


def model_paths(name, root, *, fetch=False):
    manifest, digest = load_manifest(MANIFESTS / f"yolox-{name}.json")
    labels = manifest["labels"]
    label_path = checked_file(MANIFESTS / labels["path"], labels["sha256"])
    weights = manifest["weights"]
    weights_path = root / weights["path"]
    if fetch:
        download(weights_path, weights["sha256"], weights["url"])
    else:
        checked_file(weights_path, weights["sha256"])
    return manifest, digest, weights_path, label_path


def get_annotation(root, entry, *, fetch=False):
    annotation_path = root / entry["path"]
    if annotation_path.exists() or not fetch:
        return checked_file(annotation_path, entry["sha256"])
    archive = entry["archive"]
    archive_path = download(root / archive["path"], archive["sha256"], archive["url"])

    def extract(stream):
        with zipfile.ZipFile(archive_path) as zip_file, zip_file.open(entry["path"]) as source:
            shutil.copyfileobj(source, stream)

    return materialize(annotation_path, entry["sha256"], extract)


def observations(manifest_path, root, *, fetch=False):
    manifest, digest = load_manifest(manifest_path)
    annotation_path = get_annotation(root, manifest["annotation"], fetch=fetch)
    with annotation_path.open(encoding="utf-8") as stream:
        annotation = json.load(stream)
    image_by_id = {image["id"]: image for image in annotation["images"]}
    image_ids = set()
    ordered = []
    for entry in manifest["images"]:
        image_id = entry["id"]
        if image_id in image_ids:
            raise ValueError(f"duplicate COCO image ID {image_id}")
        image = image_by_id[image_id]
        expected = f"val2017/{image['file_name']}"
        if entry["path"] != expected:
            raise ValueError(f"COCO filename mismatch for {image_id}")
        image_ids.add(image_id)
        path = root / expected
        if fetch:
            download(path, entry["sha256"], manifest["image_base_url"] + expected)
        else:
            checked_file(path, entry["sha256"])
        ordered.append((entry, path))
    if not ordered:
        raise ValueError("dataset manifest has no observations")
    return digest, ordered
