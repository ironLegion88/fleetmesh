"""Shared YOLOX ONNX Runtime path for the requester and helper."""

from dataclasses import dataclass
from io import BytesIO
import json
from pathlib import Path
from time import monotonic_ns

import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image, UnidentifiedImageError

from .artifacts import model_paths


class InvalidImage(ValueError):
    pass


@dataclass(frozen=True)
class Detection:
    class_id: int
    confidence: float
    xmin: float
    ymin: float
    xmax: float
    ymax: float


@dataclass(frozen=True)
class ModelOptions:
    providers: tuple[str, ...]
    intra_op_threads: int


class Detector:
    def __init__(self, name, root, options, *, profile_prefix=None):
        model, self.manifest_digest, weights, labels = model_paths(name, root)
        self.model = model
        self.labels = json.loads(labels.read_bytes())
        self.options = options
        self.profile_prefix = profile_prefix
        available = ort.get_available_providers()
        missing = set(options.providers) - set(available)
        if missing:
            raise ValueError(f"requested provider unavailable: {sorted(missing)}; available: {available}")
        session_options = ort.SessionOptions()
        session_options.intra_op_num_threads = options.intra_op_threads
        if profile_prefix is not None:
            profile_prefix.parent.mkdir(parents=True, exist_ok=True)
            session_options.enable_profiling = True
            session_options.profile_file_prefix = str(profile_prefix)
        self.session = ort.InferenceSession(weights, sess_options=session_options, providers=list(options.providers))
        self.session.disable_fallback()
        if any(provider not in self.session.get_providers() for provider in options.providers):
            raise RuntimeError(f"configured ONNX Runtime providers failed to initialize: {self.session.get_providers()}")
        input_node, = self.session.get_inputs()
        output_node, = self.session.get_outputs()
        self.width = model["input"]["width"]
        self.height = model["input"]["height"]
        self.input_name = input_node.name
        self.output_name = output_node.name
        grids = []
        strides = []
        for stride in model["output"]["strides"]:
            x, y = np.meshgrid(np.arange(self.width // stride), np.arange(self.height // stride))
            grids.append(np.column_stack((x.ravel(), y.ravel())))
            strides.append(np.full(x.size, stride))
        self.grid = np.concatenate(grids).astype(np.float32)
        self.strides = np.concatenate(strides).astype(np.float32)[:, None]
        if (input_node.shape != [1, 3, self.height, self.width]
                or input_node.type != "tensor(float)"
                or output_node.shape != [1, len(self.grid), len(self.labels) + 5]
                or output_node.type != "tensor(float)"):
            raise ValueError("ONNX graph shape or type differs from the pinned YOLOX contract")

    def environment(self):
        return {
            "onnxruntime_version": ort.__version__,
            "opencv_version": cv2.__version__,
            "numpy_version": np.__version__,
            "manifest_sha256": self.manifest_digest.hex(),
            "weights_sha256": self.model["weights"]["sha256"],
            "requested_providers": self.options.providers,
            "available_providers": ort.get_available_providers(),
            "session_providers": self.session.get_providers(),
            "session_provider_options": self.session.get_provider_options(),
            "intra_op_threads": self.options.intra_op_threads,
        }

    def finish_profile(self):
        path = Path(self.session.end_profiling())
        operators = {}
        for event in json.loads(path.read_bytes()):
            args = event.get("args", {})
            provider = args.get("provider")
            if event.get("cat") == "Node" and provider:
                operator = args.get("op_name", event["name"])
                by_operator = operators.setdefault(provider, {})
                by_operator[operator] = by_operator.get(operator, 0) + 1
        if not operators:
            raise RuntimeError(f"no executed ONNX Runtime node provider events in {path}")
        return {"raw_ort_profile": str(path), "operator_events_by_provider": operators}

    def infer(self, jpeg, max_pixels):
        started = monotonic_ns()
        image = decode_jpeg(jpeg, max_pixels)
        decoded = monotonic_ns()
        image_height, image_width = image.shape[:2]
        ratio = min(self.height / image_height, self.width / image_width)
        dimensions = (max(1, int(image_width * ratio)), max(1, int(image_height * ratio)))
        resized = cv2.resize(image, dimensions, interpolation=cv2.INTER_LINEAR)
        padded = np.full((self.height, self.width, 3), self.model["input"]["pad"], dtype=np.uint8)
        padded[:dimensions[1], :dimensions[0]] = resized
        tensor = np.ascontiguousarray(padded.transpose(2, 0, 1)[None], dtype=np.float32)
        preprocessed = monotonic_ns()
        output, = self.session.run([self.output_name], {self.input_name: tensor})
        executed = monotonic_ns()
        detections = self._detections(output[0], ratio, image_width, image_height)
        completed = monotonic_ns()
        return detections, {
            "decode_ns": decoded - started,
            "preprocess_ns": preprocessed - decoded,
            "onnx_start_ns": preprocessed,
            "onnx_done_ns": executed,
            "onnx_ns": executed - preprocessed,
            "postprocess_ns": completed - executed,
            "service_ns": completed - started,
        }

    def _detections(self, values, ratio, image_width, image_height):
        if not np.isfinite(values).all():
            raise RuntimeError("non-finite YOLOX output")
        settings = self.model["output"]
        tolerance = settings["probability_rounding_tolerance"]
        probabilities = values[:, 4:]
        if np.any((probabilities < -tolerance) | (probabilities > 1 + tolerance)):
            raise RuntimeError("YOLOX scores outside the pinned probability range")
        probabilities = np.clip(probabilities, 0, 1)
        class_probabilities = probabilities[:, 1:]
        best_ids = class_probabilities.argmax(axis=1)
        scores = probabilities[:, 0] * class_probabilities[np.arange(len(values)), best_ids]
        chosen = scores > settings["score_threshold"]
        centers = (values[chosen, :2] + self.grid[chosen]) * self.strides[chosen]
        sizes = np.exp(values[chosen, 2:4]) * self.strides[chosen]
        boxes = np.column_stack((centers - sizes / 2, centers + sizes / 2)) / ratio
        if not np.isfinite(boxes).all():
            raise RuntimeError("non-finite decoded YOLOX boxes")
        scores = scores[chosen]
        class_ids = best_ids[chosen]
        selected = suppress(boxes, scores, settings["nms_threshold"])
        normalization = np.array((image_width, image_height, image_width, image_height), dtype=np.float32)
        normalized = np.clip(boxes[selected] / normalization, 0.0, 1.0)
        detections = []
        for index, box in zip(selected, normalized):
            xmin, ymin, xmax, ymax = map(float, box)
            if xmin < xmax and ymin < ymax:
                detections.append(Detection(int(class_ids[index]), float(scores[index]), xmin, ymin, xmax, ymax))
        return detections


def check_header(jpeg, max_pixels):
    """Header-only check, no decode: JPEG format and width * height within max_pixels.
    Returns (width, height) or raises InvalidImage."""
    try:
        with Image.open(BytesIO(jpeg)) as header:
            if header.format != "JPEG" or header.width * header.height > max_pixels:
                raise InvalidImage("expected a JPEG within the configured decoded pixel limit")
            return header.size
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise InvalidImage("could not read JPEG header") from exc


def decode_jpeg(jpeg, max_pixels):
    dimensions = check_header(jpeg, max_pixels)
    try:
        decoded = cv2.imdecode(np.frombuffer(jpeg, dtype=np.uint8), cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
    except cv2.error as exc:
        raise InvalidImage("could not decode JPEG") from exc
    if decoded is None or decoded.shape[:2] != dimensions[::-1]:
        raise InvalidImage("could not decode complete JPEG dimensions")
    return decoded


def suppress(boxes, scores, threshold):
    x1, y1, x2, y2 = boxes.T
    areas = (x2 - x1 + 1) * (y2 - y1 + 1)
    order = scores.argsort()[::-1]
    kept = []
    while order.size:
        head = order[0]
        tail = order[1:]
        kept.append(head)
        widths = np.maximum(0, np.minimum(x2[head], x2[tail]) - np.maximum(x1[head], x1[tail]) + 1)
        heights = np.maximum(0, np.minimum(y2[head], y2[tail]) - np.maximum(y1[head], y1[tail]) + 1)
        overlap = widths * heights
        iou = overlap / (areas[head] + areas[tail] - overlap)
        order = tail[iou <= threshold]
    return kept
