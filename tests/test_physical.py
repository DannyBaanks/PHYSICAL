"""Tests for PHYSICAL v0.1"""

import json
import tempfile
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).parent.parent))

from interpreter import load_program, run_physical, compute_hash
from interpreter.validator import validate_program
from interpreter.model import PhysicalModel


def test_add_constant():
    """input + constant -> output"""
    with tempfile.TemporaryDirectory() as tmp:
        prog = Path(tmp) / "prog.json"
        prog.write_text(json.dumps({
            "version": "0.1",
            "components": [
                {"id": "in", "type": "input", "position": [0, 0]},
                {"id": "k", "type": "constant", "value": 5, "position": [1, 0]},
                {"id": "add", "type": "add", "position": [2, 0]},
                {"id": "out", "type": "output", "position": [3, 0]}
            ],
            "connections": [
                {"from": "in", "to": "add", "port": "left"},
                {"from": "k", "to": "add", "port": "right"},
                {"from": "add", "to": "out"}
            ]
        }))
        result = run_physical(str(prog), {"in": 3})
        assert result.termination == "MAX_TICKS"
        assert result.output == {"out": 8}


def test_branch():
    """if input < 10 then 100 else -100"""
    with tempfile.TemporaryDirectory() as tmp:
        prog = Path(tmp) / "prog.json"
        prog.write_text(json.dumps({
            "version": "0.1",
            "components": [
                {"id": "in", "type": "input", "position": [0, 0]},
                {"id": "threshold", "type": "constant", "value": 10, "position": [1, 0]},
                {"id": "cmp", "type": "lt", "position": [2, 0]},
                {"id": "branch", "type": "branch", "position": [3, 0]},
                {"id": "high", "type": "constant", "value": 100, "position": [4, -1]},
                {"id": "low", "type": "constant", "value": -100, "position": [4, 1]},
                {"id": "out", "type": "output", "position": [5, 0]}
            ],
            "connections": [
                {"from": "in", "to": "cmp", "port": "left"},
                {"from": "threshold", "to": "cmp", "port": "right"},
                {"from": "cmp", "to": "branch", "port": "cond"},
                {"from": "high", "to": "branch", "port": "then"},
                {"from": "low", "to": "branch", "port": "else"},
                {"from": "branch", "to": "out"}
            ]
        }))
        # input = 5 -> < 10 -> 100
        result = run_physical(str(prog), {"in": 5})
        assert result.output == {"out": 100}
        # input = 15 -> >= 10 -> -100
        result = run_physical(str(prog), {"in": 15})
        assert result.output == {"out": -100}


def test_state_counter():
    """Counter with state: each tick increments (state outputs previous value)"""
    with tempfile.TemporaryDirectory() as tmp:
        prog = Path(tmp) / "prog.json"
        prog.write_text(json.dumps({
            "version": "0.1",
            "components": [
                {"id": "tick", "type": "input", "position": [0, 0]},
                {"id": "state", "type": "state", "params": {"initial": 0}, "position": [1, 0]},
                {"id": "one", "type": "constant", "value": 1, "position": [1, 1]},
                {"id": "add", "type": "add", "position": [2, 0]},
                {"id": "out", "type": "output", "position": [3, 0]}
            ],
            "connections": [
                {"from": "tick", "to": "state"},
                {"from": "state", "to": "add", "port": "left"},
                {"from": "one", "to": "add", "port": "right"},
                {"from": "add", "to": "state"},
                {"from": "state", "to": "out"}
            ]
        }))
        # Run 1 tick: state=0, output=0
        result = run_physical(str(prog), {"tick": 1}, max_ticks=1)
        assert result.output == {"out": 0}
        # Run 3 ticks: outputs 0, 1, 2; final output = 2
        result = run_physical(str(prog), {"tick": 1}, max_ticks=3)
        assert result.output == {"out": 2}
        # Check trace shows incrementing (state outputs previous value)
        state_outputs = [t["output"] for t in result.trace if t["component"] == "state"]
        assert state_outputs == [0, 0, 1]  # tick 0, 1, 2
        # Para ver incremento, necesitamos múltiples ticks
        # El executor corre max_ticks pero solo inyecta input en tick 0


def test_branch_false():
    """Branch with false condition takes 'else' path"""
    with tempfile.TemporaryDirectory() as tmp:
        prog = Path(tmp) / "prog.json"
        prog.write_text(json.dumps({
            "version": "0.1",
            "components": [
                {"id": "cond", "type": "constant", "value": 0, "position": [0, 0]},
                {"id": "then_val", "type": "constant", "value": 99, "position": [1, -1]},
                {"id": "else_val", "type": "constant", "value": 42, "position": [1, 1]},
                {"id": "branch", "type": "branch", "position": [2, 0]},
                {"id": "out", "type": "output", "position": [3, 0]}
            ],
            "connections": [
                {"from": "cond", "to": "branch", "port": "cond"},
                {"from": "then_val", "to": "branch", "port": "then"},
                {"from": "else_val", "to": "branch", "port": "else"},
                {"from": "branch", "to": "out"}
            ]
        }))
        # cond=0 (falso) -> branch devuelve else=42
        result = run_physical(str(prog))
        assert result.output == {"out": 42}


def test_validation_valid():
    """Programa válido pasa validación"""
    prog = {
        "version": "0.1",
        "components": [
            {"id": "in", "type": "input", "position": [0, 0]},
            {"id": "out", "type": "output", "position": [1, 0]}
        ],
        "connections": [{"from": "in", "to": "out"}]
    }
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(prog, f)
        fname = f.name
    try:
        program = load_program(fname)
        result = validate_program(program)
        assert result.valid
    finally:
        import os
        os.unlink(fname)


def test_validation_duplicate_ids():
    """IDs duplicados -> error"""
    prog = {
        "version": "0.1",
        "components": [
            {"id": "a", "type": "input", "position": [0, 0]},
            {"id": "a", "type": "output", "position": [1, 0]}
        ],
        "connections": []
    }
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(prog, f)
        fname = f.name
    try:
        program = load_program(fname)
        result = validate_program(program)
        assert not result.valid
        assert any("Duplicate" in e for e in result.errors)
    finally:
        import os
        os.unlink(fname)


def test_validation_unknown_type():
    """Tipo desconocido -> error"""
    prog = {
        "version": "0.1",
        "components": [{"id": "a", "type": "foobar", "position": [0, 0]}],
        "connections": []
    }
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(prog, f)
        fname = f.name
    try:
        program = load_program(fname)
        result = validate_program(program)
        assert not result.valid
        assert any("unknown type" in e for e in result.errors)
    finally:
        import os
        os.unlink(fname)


def test_validation_memoryless_cycle():
    """Ciclo sin memoria -> error"""
    # Dos componentes dup (1 entrada cada uno, sin memoria) conectados en ciclo
    prog = {
        "version": "0.1",
        "components": [
            {"id": "a", "type": "dup", "position": [0, 0]},
            {"id": "b", "type": "dup", "position": [1, 0]}
        ],
        "connections": [
            {"from": "a", "to": "b"},
            {"from": "b", "to": "a"}
        ]
    }
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(prog, f)
        fname = f.name
    try:
        program = load_program(fname)
        result = validate_program(program)
        assert not result.valid
        assert any("Memoryless" in e for e in result.errors)
    finally:
        import os
        os.unlink(fname)


def test_validation_disconnected_warning():
    """Componente desconectado -> warning"""
    prog = {
        "version": "0.1",
        "components": [
            {"id": "in", "type": "input", "position": [0, 0]},
            {"id": "out", "type": "output", "position": [1, 0]},
            {"id": "orphan", "type": "constant", "value": 42, "position": [10, 10]}
        ],
        "connections": [{"from": "in", "to": "out"}]
    }
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(prog, f)
        fname = f.name
    try:
        program = load_program(fname)
        result = validate_program(program)
        assert result.valid
        assert any("orphan" in w or "Unused" in w or "disconnect" in w.lower() for w in result.warnings)
    finally:
        import os
        os.unlink(fname)


def test_determinism():
    """Mismo programa + mismos inputs = mismo output"""
    with tempfile.TemporaryDirectory() as tmp:
        prog = Path(tmp) / "prog.json"
        prog.write_text(json.dumps({
            "version": "0.1",
            "components": [
                {"id": "in", "type": "input", "position": [0, 0]},
                {"id": "k", "type": "constant", "value": 5, "position": [1, 0]},
                {"id": "add", "type": "add", "position": [2, 0]},
                {"id": "out", "type": "output", "position": [3, 0]}
            ],
            "connections": [
                {"from": "in", "to": "add", "port": "left"},
                {"from": "k", "to": "add", "port": "right"},
                {"from": "add", "to": "out"}
            ]
        }))
        r1 = run_physical(str(prog), {"in": 7})
        r2 = run_physical(str(prog), {"in": 7})
        assert r1.output == r2.output
        assert r1.trace == r2.trace


def test_hash_stable():
    """Hash determinista"""
    prog = {
        "version": "0.1",
        "components": [{"id": "a", "type": "input", "position": [0, 0]}],
        "connections": []
    }
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(prog, f)
        fname = f.name
    try:
        h1 = compute_hash(load_program(fname))
        h2 = compute_hash(load_program(fname))
        assert h1 == h2
    finally:
        import os
        os.unlink(fname)


def test_invalid_constant_input():
    """constante con entrada -> error validación"""
    prog = {
        "version": "0.1",
        "components": [
            {"id": "a", "type": "input", "position": [0, 0]},
            {"id": "b", "type": "constant", "value": 5, "position": [1, 0]}
        ],
        "connections": [{"from": "a", "to": "b"}]
    }
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
        json.dump(prog, f)
        fname = f.name
    try:
        program = load_program(fname)
        result = validate_program(program)
        assert not result.valid
        assert any("input port" in e or "no input ports" in e.lower() for e in result.errors)
    finally:
        import os
        os.unlink(fname)


if __name__ == "__main__":
    import pytest
    pytest.main([__file__, "-v"])