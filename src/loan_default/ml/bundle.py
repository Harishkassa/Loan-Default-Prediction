"""ModelBundle: model, encoder, cleaner and threshold, saved and loaded only as one unit."""
import hashlib
import json
import platform
from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as installed_version
from pathlib import Path
from typing import Any

import joblib

from loan_default.cleaning import Cleaner
from loan_default.constants import MODEL_COLUMNS
from loan_default.errors import ArtifactLoadError
from loan_default.ml.encoding import FeatureEncoder

PARTS = ("model.pkl", "encoder.pkl", "cleaner.pkl")
METADATA_FILE = "metadata.json"
LIBRARIES = ("scikit-learn", "xgboost", "pandas", "numpy", "scipy", "joblib")


@dataclass(frozen=True)
class ModelBundle:
    """Everything needed to score an applicant. Parts of different bundles are never mixed."""

    model: Any
    encoder: FeatureEncoder
    cleaner: Cleaner
    threshold: float
    version: str
    metadata: dict = field(default_factory=dict)

    def save(self, folder: str | Path) -> None:
        """Write a new bundle folder. An existing folder is never overwritten."""
        folder = Path(folder)
        folder.mkdir(parents=True)  # raises FileExistsError if it is already there
        joblib.dump(self.model, folder / "model.pkl")
        self.encoder.save(folder / "encoder.pkl")
        self.cleaner.save(folder / "cleaner.pkl")

        fingerprints = {name: file_sha256(folder / name) for name in PARTS}
        metadata = {
            **self.metadata,
            "version": self.version,
            "threshold": self.threshold,
            "fingerprints": fingerprints,
            "bundle_id": _bundle_id(self.version, self.threshold, fingerprints),
            "library_versions": _library_versions(),
        }
        # Written last: a folder without it is incomplete and will not load.
        (folder / METADATA_FILE).write_text(json.dumps(metadata, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, folder: str | Path) -> "ModelBundle":
        """Load a bundle, or raise ArtifactLoadError if it is incomplete, mixed, changed, or
        made with other library versions. All checks run before any pickle is opened."""
        folder = Path(folder)
        metadata = _read_metadata(folder)
        _check_parts(folder, metadata)
        _check_libraries(metadata["library_versions"])

        encoder = FeatureEncoder.load(folder / "encoder.pkl")
        cleaner = Cleaner.load(folder / "cleaner.pkl")
        try:
            model = joblib.load(folder / "model.pkl")
            columns = tuple(model.feature_names_in_)
        except Exception as error:
            raise ArtifactLoadError(f"Cannot load model from {folder}: {error}") from error
        if columns != MODEL_COLUMNS:
            raise ArtifactLoadError(f"The model in {folder} expects other columns")

        return cls(model, encoder, cleaner, metadata["threshold"], metadata["version"], metadata)


def file_sha256(path: str | Path) -> str:
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _bundle_id(version: str, threshold: float, fingerprints: dict[str, str]) -> str:
    """Derived from the contents, so changing the version, threshold or any part changes it."""
    content = json.dumps([version, threshold, [fingerprints[name] for name in PARTS]])
    return hashlib.sha256(content.encode()).hexdigest()[:16]


def _library_versions() -> dict[str, str]:
    versions = {"python": ".".join(platform.python_version_tuple()[:2])}
    for name in LIBRARIES:
        try:
            versions[name] = installed_version(name)
        except PackageNotFoundError:
            versions[name] = "not installed"
    return versions


def _read_metadata(folder: Path) -> dict:
    path = folder / METADATA_FILE
    try:
        metadata = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ArtifactLoadError(f"Cannot read {path}: {error}") from error
    needed = ("version", "threshold", "fingerprints", "bundle_id", "library_versions")
    missing = [key for key in needed if key not in metadata]
    if missing:
        raise ArtifactLoadError(f"{path} is missing: {', '.join(missing)}")
    return metadata


def _check_parts(folder: Path, metadata: dict) -> None:
    fingerprints = metadata["fingerprints"]
    for name in PARTS:
        if not (folder / name).is_file():
            raise ArtifactLoadError(f"{folder} has no {name}")
        if fingerprints.get(name) != file_sha256(folder / name):
            raise ArtifactLoadError(f"{name} does not belong to the bundle in {folder}")
    if metadata["bundle_id"] != _bundle_id(
        metadata["version"], metadata["threshold"], fingerprints
    ):
        raise ArtifactLoadError(f"{METADATA_FILE} in {folder} was changed after saving")


def _check_libraries(saved: dict[str, str]) -> None:
    installed = _library_versions()
    different = [
        f"{name} {saved.get(name)} (installed {installed[name]})"
        for name in installed
        if saved.get(name) != installed[name]
    ]
    if different:
        raise ArtifactLoadError(f"Bundle was made with other versions: {', '.join(different)}")
