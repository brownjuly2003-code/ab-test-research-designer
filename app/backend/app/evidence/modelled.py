"""The exact frozen designs presented by the modelled Workbench."""

from pathlib import Path
from typing import Final

from app.backend.app.evidence.protocol_io import FrozenProtocol, freeze, load_protocol

_EXAMPLES = Path(__file__).resolve().parents[4] / "examples"
MODELLED_REVISIONS: Final = {
    "synthetic": "sha256:3f834f375ebc69d804b57ddd7b1561b3399d641f81bbc14d3ef0f38f64987a41",
    "synthetic-guardrails": "sha256:ef06ea3ba04be7fcef725c76f095569e9079add8c6ee49fa42c891902421cddd",
}


def load_modelled_example(example: str, *, root: Path = _EXAMPLES) -> FrozenProtocol:
    if example not in MODELLED_REVISIONS:
        raise ValueError("Unknown modelled example")
    frozen = freeze(load_protocol(root / example / "protocol.yaml"))
    if frozen.protocol_revision_id != MODELLED_REVISIONS[example]:
        raise ValueError("Unexpected modelled protocol revision")
    return frozen
