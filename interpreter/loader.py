"""PHYSICAL Loader — Carga y parseo de representaciones JSON."""

from __future__ import annotations
import json
from pathlib import Path
from typing import Any, Dict, List, Optional
from dataclasses import dataclass, field


@dataclass
class Component:
    id: str
    type: str
    position: List[int] = field(default_factory=lambda: [0, 0])
    value: Any = None
    params: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if not isinstance(self.id, str) or not self.id:
            raise ValueError(f"Component id must be non-empty string: {self.id}")


@dataclass
class Connection:
    from_id: str
    to_id: str
    port: Optional[str] = None          # puerto de entrada del destino
    out_port: Optional[str] = None      # puerto de salida del origen (opcional)
    params: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if not self.from_id or not self.to_id:
            raise ValueError(f"Connection requires from/to: {self}")


@dataclass
class PhysicalProgram:
    version: str
    components: List[Component] = field(default_factory=list)
    connections: List[Connection] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def get_component(self, cid: str) -> Optional[Component]:
        for c in self.components:
            if c.id == cid:
                return c
        return None

    def component_ids(self) -> List[str]:
        return [c.id for c in self.components]


def load_program(path: str) -> PhysicalProgram:
    """Carga un programa PHYSICAL desde archivo JSON."""
    path = Path(path)
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    if "version" not in data:
        raise ValueError("Missing 'version' field")

    components = [
        Component(
            id=c["id"],
            type=c["type"],
            position=c.get("position", [0, 0]),
            value=c.get("value"),
            params=c.get("params", {}),
        )
        for c in data.get("components", [])
    ]

    connections = [
        Connection(
            from_id=conn["from"],
            to_id=conn["to"],
            port=conn.get("port"),
            out_port=conn.get("out_port"),
            params=conn.get("params", {}),
        )
        for conn in data.get("connections", [])
    ]

    return PhysicalProgram(
        version=data["version"],
        components=components,
        connections=connections,
        metadata=data.get("metadata", {}),
    )


def compute_hash(program: PhysicalProgram) -> str:
    """Hash determinista de la representación (estructura + valores)."""
    import hashlib
    # Serialización canónica ordenada
    serializable = {
        "version": program.version,
        "components": sorted([
            {
                "id": c.id,
                "type": c.type,
                "position": c.position,
                "value": c.value,
                "params": c.params,
            }
            for c in program.components
        ], key=lambda x: x["id"]),
        "connections": sorted([
            {
                "from": conn.from_id,
                "to": conn.to_id,
                "port": conn.port,
                "params": conn.params,
            }
            for conn in program.connections
        ], key=lambda x: (x["from"], x["to"], x["port"] or "")),
        "metadata": program.metadata,
    }
    return hashlib.sha256(json.dumps(serializable, sort_keys=True, separators=(",", ":")).encode()).hexdigest()