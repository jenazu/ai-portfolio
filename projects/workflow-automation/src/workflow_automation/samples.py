"""Load the bundled synthetic messages."""

from __future__ import annotations

from pathlib import Path

from pydantic import TypeAdapter

from .schemas import LabeledSample

SAMPLES_PATH = Path(__file__).resolve().parents[2] / "data" / "samples.json"

_adapter = TypeAdapter(list[LabeledSample])


def load_samples(path: str | Path = SAMPLES_PATH) -> list[LabeledSample]:
    """Read and validate a samples file (a JSON array of labeled messages)."""
    return _adapter.validate_json(Path(path).read_bytes())
