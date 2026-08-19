"""PHYSICAL Semantic Model — Modelo ejecutable construido tras validación."""

from __future__ import annotations
from typing import Dict, List, Optional, Any, Callable
from dataclasses import dataclass, field
from collections import defaultdict
import math

from .loader import PhysicalProgram, Component, Connection


@dataclass
class PortRef:
    """Referencia a un puerto de un componente."""
    comp_id: str
    port: str


@dataclass
class CompiledComponent:
    """Componente compilado listo para ejecución."""
    id: str
    type: str
    position: List[int]
    value: Any = None  # valor principal (para compatibilidad)
    params: Dict[str, Any] = field(default_factory=dict)

    # Puertos resueltos
    in_ports: Dict[str, PortRef] = field(default_factory=dict)   # port_name -> PortRef
    out_ports: Dict[str, PortRef] = field(default_factory=dict)  # port_name -> PortRef

    # Múltiples salidas (para componentes como dup, tape)
    outputs: Dict[str, Any] = field(default_factory=dict)  # port_name -> value

    # Estado interno para componentes con memoria
    internal_state: Any = None

    # Función de ejecución (se asigna en compilación)
    exec_fn: Optional[Callable] = None


# Tabla de puertos por tipo de componente (spec §4)
PORT_TABLE: Dict[str, Dict[str, List[str]]] = {
    "input":      {"in": [], "out": ["out"]},
    "output":     {"in": ["in"], "out": []},
    "constant":   {"in": [], "out": ["out"]},
    "dup":        {"in": ["in"], "out": ["out1", "out2"]},
    "merge":      {"in": ["left", "right"], "out": ["out"]},
    "add":        {"in": ["left", "right"], "out": ["out"]},
    "sub":        {"in": ["left", "right"], "out": ["out"]},
    "mul":        {"in": ["left", "right"], "out": ["out"]},
    "eq":         {"in": ["left", "right"], "out": ["out"]},
    "lt":         {"in": ["left", "right"], "out": ["out"]},
    "branch":     {"in": ["cond", "then", "else"], "out": ["out"]},
    "state":      {"in": ["in"], "out": ["out"]},
    "delay":      {"in": ["in"], "out": ["out"]},
    "feedback":   {"in": ["in"], "out": ["out"]},
    "tape":       {"in": ["write", "move"], "out": ["read", "pos"]},
}

# Tipos con memoria interna (spec §5)
MEMORY_TYPES = {"state", "delay", "feedback", "tape"}


class PhysicalModel:
    """Modelo semántico compilado listo para ejecutar."""

    def __init__(self, program: "PhysicalProgram"):
        self.program = program
        self.components: Dict[str, CompiledComponent] = {}
        self.input_ids: List[str] = []
        self.output_ids: List[str] = []
        self.topo_order: List[str] = []
        self._compile()

    def _compile(self):
        # 1. Crear componentes compilados
        for c in self.program.components:
            cc = CompiledComponent(
                id=c.id,
                type=c.type,
                position=c.position,
                value=c.value,
                params=c.params,
            )
            self.components[c.id] = cc
            if c.type == "input":
                self.input_ids.append(c.id)
            elif c.type == "output":
                self.output_ids.append(c.id)

        # 2. Resolver puertos y conexiones
        for conn in self.program.connections:
            src = self.components[conn.from_id]
            dst = self.components[conn.to_id]

            src_ports = PORT_TABLE[src.type]["out"]
            dst_ports = PORT_TABLE[dst.type]["in"]

            # El campo 'port' en la conexión se refiere al PUERTO DE ENTRADA del destino
            in_port = conn.port
            if in_port and in_port not in dst_ports:
                in_port = dst_ports[0] if dst_ports else None
            elif not in_port:
                in_port = dst_ports[0] if dst_ports else None

            # El puerto de salida del origen: si la conexión especifica out_port, úsalo;
            # si no, usa el primer puerto disponible (para compatibilidad hacia atrás)
            src_out_ports = PORT_TABLE[src.type]["out"]
            out_port = conn.out_port if conn.out_port and conn.out_port in src_out_ports else (src_out_ports[0] if src_out_ports else None)

            if out_port:
                src.out_ports[out_port] = PortRef(dst.id, in_port or "in")
            if in_port:
                dst.in_ports[in_port] = PortRef(conn.from_id, out_port or "out")

        # 2. Asignar funciones de ejecución por tipo
        for cc in self.components.values():
            cc.exec_fn = EXEC_FUNCTIONS.get(cc.type, exec_nop)

        # 3. Inicializar estado interno para componentes con memoria
        for cc in self.components.values():
            if cc.type in MEMORY_TYPES:
                if cc.type == "tape":
                    cc.internal_state = {"cells": {}, "head": 0}
                else:
                    cc.internal_state = cc.params.get("initial", 0)

        # 4. Orden topológico (Kahn)
        self.topo_order = self._topological_sort()

    def _topological_sort(self) -> List[str]:
        """Orden topológico de ejecución (Kahn)."""
        adj: Dict[str, List[str]] = defaultdict(list)
        indegree: Dict[str, int] = defaultdict(int)

        for comp_id in self.components:
            indegree[comp_id] = 0

        for conn in self.program.connections:
            adj[conn.from_id].append(conn.to_id)
            indegree[conn.to_id] += 1

        queue = [cid for cid, deg in indegree.items() if deg == 0]
        order = []

        while queue:
            cid = queue.pop(0)
            order.append(cid)
            for nxt in adj.get(cid, []):
                indegree[nxt] -= 1
                if indegree[nxt] == 0:
                    queue.append(nxt)

        if len(order) != len(self.components):
            remaining = [cid for cid in self.components if cid not in order]
            order.extend(remaining)

        return order


def get_input_values(cc: CompiledComponent, model: PhysicalModel, external_inputs: Dict[str, Any]) -> Dict[str, Any]:
    """Obtiene valores de entrada para un componente."""
    values = {}
    for port_name, port_ref in cc.in_ports.items():
        src_cc = model.components[port_ref.comp_id]
        if src_cc.type == "input":
            values[port_name] = external_inputs.get(port_ref.comp_id, 0)
        elif src_cc.type == "tape":
            # Tape has multiple outputs: read, pos
            requested_port = port_ref.port or "read"
            values[port_name] = src_cc.outputs.get(requested_port, src_cc.value)
        elif src_cc.type == "dup":
            requested_port = port_ref.port or "out1"
            values[port_name] = src_cc.outputs.get(requested_port, src_cc.value)
        else:
            values[port_name] = src_cc.internal_state if src_cc.type in MEMORY_TYPES else src_cc.value
    return values


def exec_nop(cc: CompiledComponent, model: PhysicalModel, external_inputs: Dict[str, Any]):
    pass


def exec_input(cc: CompiledComponent, model: PhysicalModel, external_inputs: Dict[str, Any]):
    cc.value = external_inputs.get(cc.id, 0)


def exec_output(cc: CompiledComponent, model: PhysicalModel, external_inputs: Dict[str, Any]):
    vals = get_input_values(cc, model, external_inputs)
    cc.value = vals.get("in", 0)


def exec_constant(cc: CompiledComponent, model: PhysicalModel, external_inputs: Dict[str, Any]):
    cc.value = cc.value if cc.value is not None else 0


def exec_dup(cc: CompiledComponent, model: PhysicalModel, external_inputs: Dict[str, Any]):
    vals = get_input_values(cc, model, external_inputs)
    v = vals.get("in", 0)
    cc.value = v
    cc.outputs["out1"] = v
    cc.outputs["out2"] = v


def exec_merge(cc: CompiledComponent, model: PhysicalModel, external_inputs: Dict[str, Any]):
    vals = get_input_values(cc, model, external_inputs)
    cc.value = (vals.get("left", 0) + vals.get("right", 0)) & 0xFFFFFFFFFFFFFFFF


def exec_add(cc: CompiledComponent, model: PhysicalModel, external_inputs: Dict[str, Any]):
    vals = get_input_values(cc, model, external_inputs)
    cc.value = (vals.get("left", 0) + vals.get("right", 0)) & 0xFFFFFFFFFFFFFFFF


def exec_sub(cc: CompiledComponent, model: PhysicalModel, external_inputs: Dict[str, Any]):
    vals = get_input_values(cc, model, external_inputs)
    cc.value = (vals.get("left", 0) - vals.get("right", 0)) & 0xFFFFFFFFFFFFFFFF


def exec_mul(cc: CompiledComponent, model: PhysicalModel, external_inputs: Dict[str, Any]):
    vals = get_input_values(cc, model, external_inputs)
    cc.value = (vals.get("left", 0) * vals.get("right", 0)) & 0xFFFFFFFFFFFFFFFF


def exec_eq(cc: CompiledComponent, model: PhysicalModel, external_inputs: Dict[str, Any]):
    vals = get_input_values(cc, model, external_inputs)
    cc.value = 1 if vals.get("left", 0) == vals.get("right", 0) else 0


def exec_lt(cc: CompiledComponent, model: PhysicalModel, external_inputs: Dict[str, Any]):
    vals = get_input_values(cc, model, external_inputs)
    cc.value = 1 if vals.get("left", 0) < vals.get("right", 0) else 0


def exec_branch(cc: CompiledComponent, model: PhysicalModel, external_inputs: Dict[str, Any]):
    vals = get_input_values(cc, model, external_inputs)
    cond = vals.get("cond", 0)
    then_val = vals.get("then", 0)
    else_val = vals.get("else", 0)
    cc.value = then_val if cond != 0 else else_val


def exec_state(cc: CompiledComponent, model: PhysicalModel, external_inputs: Dict[str, Any]):
    """Memoria: salida = estado anterior; estado ← entrada (si hay entrada válida)."""
    vals = get_input_values(cc, model, external_inputs)
    inp = vals.get("in")
    cc.value = cc.internal_state
    if inp is not None:
        cc.internal_state = inp


def exec_delay(cc: CompiledComponent, model: PhysicalModel, external_inputs: Dict[str, Any]):
    """Retardo de 1 tick: salida = estado anterior; estado ← entrada (si hay entrada válida)."""
    vals = get_input_values(cc, model, external_inputs)
    inp = vals.get("in")
    cc.value = cc.internal_state
    if inp is not None:
        cc.internal_state = inp


def exec_feedback(cc: CompiledComponent, model: PhysicalModel, external_inputs: Dict[str, Any]):
    """Alias explícito de state/feedback loop."""
    vals = get_input_values(cc, model, external_inputs)
    inp = vals.get("in")
    cc.value = cc.internal_state
    if inp is not None:
        cc.internal_state = inp


def exec_tape(cc: CompiledComponent, model: PhysicalModel, external_inputs: Dict[str, Any]):
    """Cinta de Turing ilimitada: read/write/move.
    
    Estado interno: dict con 'cells' (dict[int, int]), 'head' (int).
    Puertos de entrada:
      - 'write': valor a escribir en la celda actual
      - 'move': -1 (izquierda), 0 (stay), +1 (derecha)
    Puertos de salida:
      - 'read': valor de la celda actual
      - 'pos': posición actual del cabezal
    """
    if cc.internal_state is None:
        cc.internal_state = {"cells": {}, "head": 0}
    
    state = cc.internal_state
    cells = state["cells"]
    head = state["head"]
    
    vals = get_input_values(cc, model, external_inputs)
    
    read_val = cells.get(head, 0)
    
    write_val = vals.get("write")
    if write_val is not None:
        cells[head] = int(write_val) & 0xFFFFFFFFFFFFFFFF
    
    move = vals.get("move")
    if move is not None:
        move = int(move)
        if move < 0:
            head -= 1
        elif move > 0:
            head += 1
        state["head"] = head
    
    state["head"] = head
    cc.internal_state = state
    
    cc.value = read_val
    cc.outputs["read"] = read_val
    cc.outputs["pos"] = head


# Mapa de funciones de ejecución
EXEC_FUNCTIONS: Dict[str, Callable] = {
    "nop": exec_nop,
    "input": exec_input,
    "output": exec_output,
    "constant": exec_constant,
    "dup": exec_dup,
    "merge": exec_merge,
    "add": exec_add,
    "sub": exec_sub,
    "mul": exec_mul,
    "eq": exec_eq,
    "lt": exec_lt,
    "branch": exec_branch,
    "state": exec_state,
    "delay": exec_delay,
    "feedback": exec_feedback,
    "tape": exec_tape,
}


class PhysicalModel:
    """Modelo semántico compilado listo para ejecutar."""

    def __init__(self, program: "PhysicalProgram"):
        self.program = program
        self.components: Dict[str, CompiledComponent] = {}
        self.input_ids: List[str] = []
        self.output_ids: List[str] = []
        self.topo_order: List[str] = []
        self._compile()

    def _compile(self):
        for c in self.program.components:
            cc = CompiledComponent(
                id=c.id,
                type=c.type,
                position=c.position,
                value=c.value,
                params=c.params,
            )
            self.components[c.id] = cc
            if c.type == "input":
                self.input_ids.append(c.id)
            elif c.type == "output":
                self.output_ids.append(c.id)

        for conn in self.program.connections:
            src = self.components[conn.from_id]
            dst = self.components[conn.to_id]

            src_ports = PORT_TABLE[src.type]["out"]
            dst_ports = PORT_TABLE[dst.type]["in"]

            in_port = conn.port
            if in_port and in_port not in PORT_TABLE[dst.type]["in"]:
                in_port = dst_ports[0] if dst_ports else None
            elif not in_port:
                in_port = dst_ports[0] if dst_ports else None

            src_out_ports = PORT_TABLE[src.type]["out"]
            out_port = conn.out_port if conn.out_port and conn.out_port in src_out_ports else (src_out_ports[0] if src_out_ports else None)

            if out_port:
                src.out_ports[out_port] = PortRef(dst.id, in_port or "in")
            if in_port:
                dst.in_ports[in_port] = PortRef(conn.from_id, out_port or "out")

        for cc in self.components.values():
            cc.exec_fn = EXEC_FUNCTIONS.get(cc.type, exec_nop)

        for cc in self.components.values():
            if cc.type in MEMORY_TYPES:
                if cc.type == "tape":
                    cc.internal_state = {"cells": {}, "head": 0}
                else:
                    cc.internal_state = cc.params.get("initial", 0)

        self.topo_order = self._topological_sort()

    def _topological_sort(self) -> List[str]:
        adj: Dict[str, List[str]] = defaultdict(list)
        indegree: Dict[str, int] = defaultdict(int)

        for comp_id in self.components:
            indegree[comp_id] = 0

        for conn in self.program.connections:
            adj[conn.from_id].append(conn.to_id)
            indegree[conn.to_id] += 1

        queue = [cid for cid, deg in indegree.items() if deg == 0]
        order = []

        while queue:
            cid = queue.pop(0)
            order.append(cid)
            for nxt in adj.get(cid, []):
                indegree[nxt] -= 1
                if indegree[nxt] == 0:
                    queue.append(nxt)

        if len(order) != len(self.components):
            remaining = [cid for cid in self.components if cid not in order]
            order.extend(remaining)

        return order


PORT_TABLE: Dict[str, Dict[str, List[str]]] = {
    "input":      {"in": [], "out": ["out"]},
    "output":     {"in": ["in"], "out": []},
    "constant":   {"in": [], "out": ["out"]},
    "dup":        {"in": ["in"], "out": ["out1", "out2"]},
    "merge":      {"in": ["left", "right"], "out": ["out"]},
    "add":        {"in": ["left", "right"], "out": ["out"]},
    "sub":        {"in": ["left", "right"], "out": ["out"]},
    "mul":        {"in": ["left", "right"], "out": ["out"]},
    "eq":         {"in": ["left", "right"], "out": ["out"]},
    "lt":         {"in": ["left", "right"], "out": ["out"]},
    "branch":     {"in": ["cond", "then", "else"], "out": ["out"]},
    "state":      {"in": ["in"], "out": ["out"]},
    "delay":      {"in": ["in"], "out": ["out"]},
    "feedback":   {"in": ["in"], "out": ["out"]},
    "tape":       {"in": ["write", "move"], "out": ["read", "pos"]},
}

MEMORY_TYPES = {"state", "delay", "feedback", "tape"}

EXEC_FUNCTIONS: Dict[str, Callable] = {
    "nop": exec_nop,
    "input": exec_input,
    "output": exec_output,
    "constant": exec_constant,
    "dup": exec_dup,
    "merge": exec_merge,
    "add": exec_add,
    "sub": exec_sub,
    "mul": exec_mul,
    "eq": exec_eq,
    "lt": exec_lt,
    "branch": exec_branch,
    "state": exec_state,
    "delay": exec_delay,
    "feedback": exec_feedback,
    "tape": exec_tape,
}