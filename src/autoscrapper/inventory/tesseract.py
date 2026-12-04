from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from pathlib import Path
import sys

import numpy as np
from PIL import Image
import tessdata
from tesserocr import PSM, PyTessBaseAPI

_api_lock = threading.Lock()
_api_init_lock = threading.Lock()
_api: PyTessBaseAPI | None = None
_tessdata_dir: str | None = None
_backend_info: "OcrBackendInfo | None" = None


@dataclass(frozen=True)
class OcrBackendInfo:
    tesseract_version: str
    tessdata_dir: str | None
    languages: list[str]


def _has_eng(path: Path) -> bool:
    return path.is_dir() and (path / "eng.traineddata").exists()


def _candidate_tessdata_paths() -> list[Path]:
    """
    Potential tessdata locations to try, ordered by preference.
    """
    candidates: list[Path] = []

    env_prefix = os.getenv("TESSDATA_PREFIX")
    if env_prefix:
        candidates.append(Path(env_prefix))

    try:
        candidates.append(Path(tessdata.data_path()))
    except Exception:
        pass

    # Site-packages layout: <...>/site-packages/tessdata/share/tessdata
    pkg_dir = Path(tessdata.__file__).resolve().parent
    candidates.append(pkg_dir.parent / "share" / "tessdata")

    appdata = os.getenv("APPDATA")
    if appdata:
        appdata_path = Path(appdata)
        candidates.append(appdata_path / "Python" / "share" / "tessdata")
        py_ver = f"Python{sys.version_info.major}{sys.version_info.minor}"
        candidates.append(appdata_path / "Python" / py_ver / "share" / "tessdata")

    # Deduplicate while preserving order
    seen: set[Path] = set()
    unique: list[Path] = []
    for c in candidates:
        if c not in seen:
            seen.add(c)
            unique.append(c)
    return unique


def _create_api() -> PyTessBaseAPI:
    """
    Build a shared PyTessBaseAPI instance configured for English, single block.
    """
    global _tessdata_dir
    errors: list[tuple[Path, Exception]] = []
    candidates = _candidate_tessdata_paths()

    for candidate in candidates:
        if not _has_eng(candidate):
            continue
        try:
            os.environ["TESSDATA_PREFIX"] = str(candidate)
            api = PyTessBaseAPI(path=str(candidate), lang="eng", psm=PSM.SINGLE_BLOCK)
            _tessdata_dir = str(candidate)
            return api
        except Exception as exc:
            errors.append((candidate, exc))
            continue

    searched = "\n  ".join(str(c) for c in candidates)
    detail_errors = "\n  ".join(f"{p}: {e}" for p, e in errors)
    raise RuntimeError(
        "Could not initialize Tesseract API with any tessdata location. "
        "Checked (eng.traineddata required):\n  "
        + searched
        + ("\nErrors:\n  " + detail_errors if detail_errors else "")
    )


def _record_backend_info(api: PyTessBaseAPI) -> None:
    global _backend_info
    if _backend_info is not None:
        return

    version = api.Version() if hasattr(api, "Version") else ""
    langs = api.GetAvailableLanguages() or []
    _backend_info = OcrBackendInfo(
        tesseract_version=version.strip(),
        tessdata_dir=_tessdata_dir,
        languages=sorted(langs),
    )


def _get_api() -> PyTessBaseAPI:
    """
    Lazily initialize and return the shared Tesseract API instance.
    """
    global _api
    if _api is not None:
        return _api

    with _api_init_lock:
        if _api is None:
            _api = _create_api()
            _record_backend_info(_api)
    return _api


def initialize_ocr() -> OcrBackendInfo:
    """
    Force initialization so the OCR backend is ready before the first OCR call.
    """
    api = _get_api()
    _record_backend_info(api)
    if _backend_info is None:  # pragma: no cover - defensive
        raise RuntimeError("OCR backend initialized but metadata is missing.")
    return _backend_info


def get_ocr_backend_info() -> OcrBackendInfo | None:
    """
    Return metadata about the configured OCR backend, if initialized.
    """
    return _backend_info


def _as_pil_image(image: np.ndarray) -> Image.Image:
    if image.ndim == 2:
        return Image.fromarray(image)
    if image.ndim == 3 and image.shape[2] == 3:
        # OpenCV images are BGR; convert to RGB
        return Image.fromarray(image[:, :, ::-1])
    if image.ndim == 3 and image.shape[2] == 4:
        return Image.fromarray(image[:, :, [2, 1, 0, 3]])
    raise ValueError(f"Unsupported image shape for OCR: {image.shape}")


def read_single_line(image: np.ndarray, characters: str) -> str:
    api = _get_api()
    with _api_lock:
        api.SetPageSegMode(PSM.SINGLE_LINE)
        try:
            api.SetVariable("tessedit_char_whitelist", characters)
            api.SetImage(_as_pil_image(image))
            return api.GetUTF8Text().strip()
        finally:
            api.SetVariable("tessedit_char_whitelist", "")
            api.SetPageSegMode(PSM.SINGLE_BLOCK)
