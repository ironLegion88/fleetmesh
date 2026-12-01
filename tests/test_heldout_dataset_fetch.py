import hashlib
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image

from fleetmesh import artifacts, evaluation, heldout_dataset as hd


def jpeg(width=40, height=30, seed=1):
    import random
    rng = random.Random(seed)
    image = Image.new("RGB", (width, height))
    image.putdata([(rng.randrange(256), rng.randrange(256), rng.randrange(256)) for _ in range(width * height)])
    buffer = BytesIO()
    image.save(buffer, "JPEG", quality=90)
    return buffer.getvalue()


class Source:
    """A stand-in for the COCO image server: URL -> bytes, counting what was requested."""

    def __init__(self, files):
        self.files, self.requested = files, []

    def __call__(self, request, timeout=None):
        url = request.full_url if hasattr(request, "full_url") else request
        self.requested.append(url)
        if url not in self.files:
            raise OSError("404")
        return BytesIO(self.files[url])


class FetchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.ids = [101, 202, 303]
        self.images = {i: jpeg(40 + i % 7, 30, seed=i) for i in self.ids}
        self.meta = {i: {"id": i, "file_name": f"{i:012d}.jpg", "width": 40 + i % 7, "height": 30} for i in self.ids}
        self.annotation = json.dumps({"images": list(self.meta.values())}).encode()
        self.annotation_path = self.dir / "instances_val2017.json"
        self.annotation_path.write_bytes(self.annotation)
        self.annotation_sha = hashlib.sha256(self.annotation).hexdigest()
        digest = hashlib.sha256(json.dumps(self.ids).encode()).hexdigest()
        self.ids_path = self.dir / "heldout-ids.json"
        self.ids_path.write_text(json.dumps({"ids": self.ids, "held_out_sha256": digest, "held_out_seed": 20261130}))
        self.source = Source({hd.COCO_BASE_URL + f"val2017/{self.meta[i]['file_name']}": self.images[i] for i in self.ids})

    def tearDown(self):
        self.tmp.cleanup()

    def run_build(self, **kw):
        args = dict(max_jpeg_bytes=2_097_152, max_pixels=4_194_304, expected_count=3, annotation_sha256=self.annotation_sha,
                    opener=self.source)
        args.update(kw)
        return hd.build_dataset(self.ids_path, self.annotation_path, self.dir / "data", self.dir / "manifest.json", **args)

    def test_a_clean_fetch_writes_a_manifest_that_artifacts_accepts_and_records_its_digest(self):
        record = self.run_build()
        manifest_bytes = (self.dir / "manifest.json").read_bytes()
        self.assertEqual(record["sha256"], hashlib.sha256(manifest_bytes).hexdigest())
        self.assertEqual((record["count"], record["annotation_sha256"]), (3, self.annotation_sha))
        manifest = json.loads(manifest_bytes)
        self.assertEqual([e["id"] for e in manifest["images"]], self.ids)                 # the given order
        self.assertEqual(manifest["images"][0]["path"], "val2017/000000000101.jpg")
        self.assertEqual(manifest["images"][0]["sha256"], hashlib.sha256(self.images[101]).hexdigest())
        self.assertEqual(manifest["annotation"]["archive"]["sha256"], hd.ANNOTATION_ARCHIVE["sha256"])
        self.assertEqual([o["id"] for o in record["observations"]], self.ids)
        self.assertTrue((self.dir / "manifest.json.record.json").exists())
        root = self.dir / "data"
        (root / "annotations").mkdir()
        manifest["annotation"]["path"] = "annotations/instances_val2017.json"
        (root / "annotations" / "instances_val2017.json").write_bytes(self.annotation)
        (self.dir / "m2.json").write_text(json.dumps({**manifest, "annotation": {**manifest["annotation"],
                                                                                   "sha256": self.annotation_sha}}))
        digest, ordered = artifacts.observations(self.dir / "m2.json", root)
        self.assertEqual([e["id"] for e, _ in ordered], self.ids)

    def refused(self, mutate, needle):
        mutate()
        with self.assertRaises(hd.HeldoutFetchError) as ctx:
            self.run_build()
        self.assertTrue(any(needle in f for f in ctx.exception.failures), ctx.exception.failures)
        self.assertFalse((self.dir / "manifest.json").exists())                          # all or nothing

    def url(self, i):
        return hd.COCO_BASE_URL + f"val2017/{self.meta[i]['file_name']}"

    def test_each_failed_check_refuses_the_whole_dataset_and_names_the_image(self):
        self.refused(lambda: self.source.files.__setitem__(self.url(101), b"GIF89a" + b"x" * 50), "101: not a JPEG")

    def test_size_limit_is_refused(self):
        with self.assertRaises(hd.HeldoutFetchError) as ctx:
            self.run_build(max_jpeg_bytes=100)
        self.assertEqual(len(ctx.exception.failures), 3)

    def test_pixel_limit_is_refused(self):
        with self.assertRaises(hd.HeldoutFetchError) as ctx:
            self.run_build(max_pixels=100)
        self.assertTrue(all("pixels" in f for f in ctx.exception.failures))

    def test_dimensions_must_equal_the_annotation(self):
        self.refused(lambda: self.source.files.__setitem__(self.url(202), jpeg(50, 50)), "202: decoded 50x50 differs")

    def test_a_truncated_jpeg_is_refused(self):
        self.refused(lambda: self.source.files.__setitem__(self.url(303), self.images[303][:60]), "303: cannot be decoded")

    def test_a_fetch_failure_is_a_failure_not_a_dropped_image(self):
        self.refused(lambda: self.source.files.pop(self.url(101)), "101: fetch failed")

    def test_every_failure_is_listed_not_only_the_first(self):
        self.source.files.pop(self.url(101))
        self.source.files[self.url(202)] = b"junk"
        with self.assertRaises(hd.HeldoutFetchError) as ctx:
            self.run_build()
        self.assertEqual(len(ctx.exception.failures), 2)

    def test_the_id_list_count_digest_and_annotation_pin_are_enforced(self):
        with self.assertRaises(ValueError):
            self.run_build(expected_count=300)
        with self.assertRaises(ValueError):
            self.run_build(annotation_sha256="0" * 64)
        self.ids_path.write_text(json.dumps({"ids": self.ids, "held_out_sha256": "0" * 64}))
        with self.assertRaises(ValueError):
            self.run_build()
        self.ids_path.write_text(json.dumps({"ids": [101, 101, 202]}))
        with self.assertRaises(ValueError):
            self.run_build()
        self.ids_path.write_text(json.dumps({"ids": [101, 202, 999]}))
        with self.assertRaises(ValueError):
            self.run_build()

    def test_only_the_listed_images_are_requested_and_existing_copies_are_reverified(self):
        self.run_build()
        self.assertEqual(sorted(self.source.requested), sorted(self.url(i) for i in self.ids))
        self.source.requested.clear()
        record = self.run_build()                                   # a second run reads the local copies
        self.assertEqual(self.source.requested, [])
        self.assertEqual(record["count"], 3)

    def test_the_cli_subcommand_exists(self):
        profile = self.dir / "profile.json"
        profile.write_text(json.dumps({"shared": {"max_jpeg_bytes": 10, "max_pixels": 10}}))
        with self.assertRaises(ValueError):                       # 3 IDs, not 300: refused before any fetch
            evaluation.main(["heldout-dataset", "--ids", str(self.ids_path), "--annotations", str(self.annotation_path),
                             "--root", str(self.dir / "d2"), "--out", str(self.dir / "m3.json"), "--profile", str(profile)])


if __name__ == "__main__":
    unittest.main()
