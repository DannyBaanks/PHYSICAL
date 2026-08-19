"""PHYSICAL Validator — Validación estructural pre-ejecución."""

from __future__ import annotations
from typing import Dict, List, Set, Tuple, Optional
from dataclasses import dataclass, field
from collections import defaultdict

from .loader import PhysicalProgram, Component, Connection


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

# Tipos válidos
VALID_TYPES = set(PORT_TABLE.keys())


@dataclass
class ValidationResult:
    valid: bool
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


def validate_program(program: "PhysicalProgram") -> ValidationResult:
    """Valida un programa PHYSICAL completo."""
    errors: List[str] = []
    warnings: List[str] = []

    # 1. IDs únicos
    ids = [c.id for c in program.components]
    if len(ids) != len(set(ids)):
        dupes = [x for x in ids if ids.count(x) > 1]
        errors.append(f"Duplicate component IDs: {set(dupes)}")

    # Mapa id -> componente
    comp_map: Dict[str, Component] = {c.id: c for c in program.components}

    # 2. Tipos conocidos
    for c in program.components:
        if c.type not in VALID_TYPES:
            errors.append(f"Component '{c.id}': unknown type '{c.type}'")

    # 3. Conexiones: ids existen
    for conn in program.connections:
        if conn.from_id not in comp_map:
            errors.append(f"Connection from unknown component: '{conn.from_id}'")
        if conn.to_id not in comp_map:
            errors.append(f"Connection to unknown component: '{conn.to_id}'")

    if errors:
        return ValidationResult(valid=False, errors=errors, warnings=warnings)

    # 4. Puertos válidos
    for conn in program.connections:
        src = comp_map[conn.from_id]
        dst = comp_map[conn.to_id]

        dst_in_ports = PORT_TABLE[dst.type]["in"]
        
        # Verificar que el destino tiene puertos de entrada
        if not dst_in_ports:
            errors.append(f"Component '{dst.id}' type '{dst.type}' has no input ports; cannot receive connections")
            continue  # Skip further checks for this connection

        # El campo 'port' se refiere al puerto de ENTRADA del destino
        if conn.port and conn.port not in dst_in_ports:
            errors.append(f"Component '{dst.id}' type '{dst.type}' has no input port '{conn.port}'")
        elif not conn.port and len(dst_in_ports) > 1:
            errors.append(f"Component '{dst.id}' type '{dst.type}' has multiple inputs; port required")

        # Verificar que el origen tiene al menos una salida
        src_out_ports = PORT_TABLE[src.type]["out"]
        if not src_out_ports:
            errors.append(f"Component '{src.id}' type '{src.type}' has no output ports")

    if errors:
        return ValidationResult(valid=False, errors=errors, warnings=warnings)

    # 5. Grados de conexión
    out_degree: Dict[Tuple[str, str], int] = defaultdict(int)  # (comp_id, port) -> count
    in_degree: Dict[Tuple[str, str], int] = defaultdict(int)

    for conn in program.connections:
        src = comp_map[conn.from_id]
        dst = comp_map[conn.to_id]
        src_ports = PORT_TABLE[src.type]["out"]
        dst_ports = PORT_TABLE[dst.type]["in"]

        # Puerto de entrada (especificado en la conexión)
        in_port = conn.port if conn.port and conn.port in dst_ports else (dst_ports[0] if dst_ports else None)
        # Puerto de salida (el origen usa su primer puerto disponible)
        out_port = src_ports[0] if src_ports else None

        if out_port:
            out_degree[(conn.from_id, out_port)] += 1
        if in_port:
            in_degree[(conn.to_id, in_port)] += 1

    if errors:
        return ValidationResult(valid=False, errors=errors, warnings=warnings)

    # 5b. Verificar que puertos requeridos están conectados
    for comp in program.components:
        in_ports = PORT_TABLE[comp.type]["in"]
        for port in in_ports:
            if in_degree.get((comp.id, port), 0) == 0:
                errors.append(f"Component '{comp.id}' required input port '{port}' is unconnected")

    if errors:
        return ValidationResult(valid=False, errors=errors, warnings=warnings)

    # 6. Alcanzabilidad (componentes alcanzables desde input y que llegan a output)
    reachable_from_input = _reachable_from_inputs(program, comp_map)
    reaching_output = _reaching_outputs(program, comp_map)

    for comp in program.components:
        if comp.id not in reachable_from_input and comp.type != "input":
            warnings.append(f"Component '{comp.id}' not reachable from any input")
        if comp.id not in reaching_output and comp.type != "output":
            warnings.append(f"Component '{comp.id}' does not reach any output")

    # 6b. Componentes input sin valor externo (se verifica en ejecución, pero warn aquí)
    for comp in program.components:
        if comp.type == "input":
            warnings.append(f"Input component '{comp.id}' requires external value at runtime")

    # 7. Ciclos sin memoria
    cycle_error = _check_memoryless_cycles(program, comp_map)
    if cycle_error:
        errors.append(cycle_error)

    return ValidationResult(
        valid=len(errors) == 0,
        errors=errors,
        warnings=warnings
    )


def _reachable_from_inputs(program: "PhysicalProgram", comp_map: Dict[str, Component]) -> Set[str]:
    """Componentes alcanzables desde algún input."""
    # Grafo dirigido: edges from -> to
    adj: Dict[str, List[str]] = defaultdict(list)
    for conn in program.connections:
        adj[conn.from_id].append(conn.to_id)

    inputs = [c.id for c in program.components if c.type == "input"]
    visited: Set[str] = set()
    stack = list(inputs)
    while stack:
        node = stack.pop()
        if node in visited:
            continue
        visited.add(node)
        for nxt in adj.get(node, []):
            stack.append(nxt)
    return visited


def _reaching_outputs(program: "PhysicalProgram", comp_map: Dict[str, Component]) -> Set[str]:
    """Componentes que pueden alcanzar un output (grafo reverso)."""
    radj: Dict[str, List[str]] = defaultdict(list)
    for conn in program.connections:
        radj[conn.to_id].append(conn.from_id)

    outputs = [c.id for c in program.components if c.type == "output"]
    visited: Set[str] = set()
    stack = list(outputs)
    while stack:
        node = stack.pop()
        if node in visited:
            continue
        visited.add(node)
        for nxt in radj.get(node, []):
            stack.append(nxt)
    return visited


def _check_memoryless_cycles(program: "PhysicalProgram", comp_map: Dict[str, Component]) -> Optional[str]:
    """Detecta ciclos dirigidos que no contienen ningún componente con memoria."""
    # Grafo de componentes
    adj: Dict[str, List[str]] = defaultdict(list)
    for conn in program.connections:
        adj[conn.from_id].append(conn.to_id)

    # Tarjan's SCC para encontrar ciclos
    index = 0
    indices: Dict[str, int] = {}
    lowlink: Dict[str, int] = {}
    on_stack: Set[str] = set()
    stack: List[str] = []
    sccs: List[List[str]] = []

    def strongconnect(v: str):
        nonlocal index
        indices[v] = lowlink[v] = index
        index += 1
        stack.append(v)
        on_stack.add(v)

        for w in adj.get(v, []):
            if w not in indices:
                strongconnect(w)
                lowlink[v] = min(lowlink[v], lowlink[w])
            elif w in on_stack:
                lowlink[v] = min(lowlink[v], indices[w])

        if lowlink[v] == indices[v]:
            scc = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                scc.append(w)
                if w == v:
                    break
            sccs.append(scc)

    for comp_id in comp_map:
        if comp_id not in indices:
            strongconnect(comp_id)

    # Verificar cada SCC con tamaño > 1 (o auto-ciclo)
    for scc in sccs:
        if len(scc) == 1:
            # Verificar auto-ciclo
            v = scc[0]
            if v in adj.get(v, []):
                if comp_map[v].type not in MEMORY_TYPES:
                    return f"Memoryless self-loop at component '{v}' (type '{comp_map[v].type}')"
        elif len(scc) > 1:
            # Ciclo real - verificar si tiene memoria
            has_memory = any(comp_map[v].type in MEMORY_TYPES for v in scc)
            if not has_memory:
                return f"Memoryless cycle detected: {' -> '.join(scc)}"

    return None


from dataclasses import field