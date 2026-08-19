"""PHYSICAL Executor — Motor de ejecución."""

from __future__ import annotations
from typing import Dict, List, Any, Optional
from dataclasses import dataclass, field
import time
import hashlib
import json

from .loader import PhysicalProgram, load_program, compute_hash
from .validator import validate_program, ValidationResult
from .model import PhysicalModel, MEMORY_TYPES


@dataclass
class ExecutionResult:
    program_hash: str
    representation_hash: str
    input: Dict[str, Any]
    ticks: int
    termination: str  # HALTED | MAX_TICKS | ERROR | INVALID
    output: Dict[str, Any]
    trace: List[Dict[str, Any]]
    errors: List[str]
    warnings: List[str]
    runtime_ms: float

    def to_json(self) -> str:
        return json.dumps({
            "program_hash": self.program_hash,
            "representation_hash": self.representation_hash,
            "input": self.input,
            "ticks": self.ticks,
            "termination": self.termination,
            "output": self.output,
            "trace": self.trace,
            "errors": self.errors,
            "warnings": self.warnings,
            "runtime_ms": self.runtime_ms,
        }, separators=(",", ":"))


class PhysicalExecutor:
    """Ejecuta un modelo PHYSICAL."""

    def __init__(self, program: "PhysicalProgram", max_ticks: int = 10000):
        self.program = program
        self.max_ticks = max_ticks
        self.model: Optional[PhysicalModel] = None
        self.validation: Optional[ValidationResult] = None

    def prepare(self) -> ValidationResult:
        """Valida y compila el modelo."""
        self.validation = validate_program(self.program)
        if not self.validation.valid:
            return self.validation
        self.model = PhysicalModel(self.program)
        return self.validation

    def run(self, external_inputs: Optional[Dict[str, Any]] = None) -> ExecutionResult:
        """Ejecuta el programa con las entradas dadas."""
        start = time.perf_counter()

        if self.model is None:
            self.prepare()

        if not self.validation or not self.validation.valid:
            return ExecutionResult(
                program_hash=compute_hash(self.program),
                representation_hash=compute_hash(self.program),
                input=external_inputs or {},
                ticks=0,
                termination="INVALID",
                output={},
                trace=[],
                errors=self.validation.errors if self.validation else ["Not validated"],
                warnings=self.validation.warnings if self.validation else [],
                runtime_ms=0,
            )

        model = self.model
        external_inputs = external_inputs or {}

        trace: List[Dict[str, Any]] = []
        ticks = 0
        terminated = False

        for tick in range(self.max_ticks):
            ticks = tick + 1

            # 1. Inyectar inputs externos en componentes input
            for input_id in model.input_ids:
                cc = model.components[input_id]
                cc.value = external_inputs.get(input_id, 0)
                cc.internal_state = cc.value

            # 2. Ejecutar en orden topológico
            for cid in model.topo_order:
                cc = model.components[cid]
                try:
                    cc.exec_fn(cc, model, external_inputs)
                except Exception as e:
                    elapsed = (time.perf_counter() - start) * 1000
                    return ExecutionResult(
                        program_hash=compute_hash(self.program),
                        representation_hash=compute_hash(self.program),
                        input=external_inputs,
                        ticks=ticks,
                        termination="ERROR",
                        output={},
                        trace=trace,
                        errors=[f"Runtime error in '{cid}': {e}"],
                        warnings=self.validation.warnings,
                        runtime_ms=elapsed,
                    )

                # Registrar traza para outputs y componentes con memoria
                if cc.type in ("output",) or cc.type in MEMORY_TYPES:
                    trace.append({
                        "tick": tick,
                        "component": cid,
                        "type": cc.type,
                        "output": cc.value,
                        "internal_state": cc.internal_state if cc.type in MEMORY_TYPES else None,
                    })

            # Verificar terminación: si no hay cambios en componentes con memoria
            # y no hay inputs externos cambiantes, podríamos parar temprano
            # Por simplicidad: continuar hasta max_ticks

        # Fin de ticks
        elapsed = (time.perf_counter() - start) * 1000

        # Recoger outputs finales
        final_output = {}
        for oid in model.output_ids:
            cc = model.components[oid]
            final_output[oid] = cc.value

        return ExecutionResult(
            program_hash=compute_hash(self.program),
            representation_hash=compute_hash(self.program),
            input=external_inputs,
            ticks=ticks,
            termination="MAX_TICKS",
            output=final_output,
            trace=trace,
            errors=[],
            warnings=self.validation.warnings,
            runtime_ms=elapsed,
        )


def run_physical(program_path: str, inputs: Optional[Dict[str, Any]] = None, max_ticks: int = 10000) -> ExecutionResult:
    """Función de conveniencia: carga, valida y ejecuta."""
    program = load_program(program_path)
    executor = PhysicalExecutor(program, max_ticks)
    return executor.run(inputs)