#!/usr/bin/env python3
"""PHYSICAL v0.1 — CLI Entry Point."""

from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

# Importar del paquete interpreter
sys.path.insert(0, str(Path(__file__).parent))
from interpreter import load_program, run_physical, PhysicalExecutor, PhysicalProgram, compute_hash
from interpreter.validator import validate_program


def cmd_validate(args):
    program = load_program(args.file)
    result = validate_program(program)
    print(json.dumps({
        "valid": result.valid,
        "errors": result.errors,
        "warnings": result.warnings,
    }, indent=2))
    sys.exit(0 if result.valid else 1)


def cmd_run(args):
    inputs = {}
    if args.input:
        for kv in args.input:
            if "=" in kv:
                k, v = kv.split("=", 1)
                try:
                    inputs[k] = json.loads(v)
                except json.JSONDecodeError:
                    inputs[k] = v

    result = run_physical(args.file, inputs, args.max_ticks)
    if args.json:
        print(result.to_json())
    else:
        print(f"Termination: {result.termination}")
        print(f"Ticks: {result.ticks}")
        print(f"Output: {result.output}")
        if result.errors:
            print(f"Errors: {result.errors}")
        if result.warnings:
            print(f"Warnings: {result.warnings}")
        print(f"Runtime: {result.runtime_ms:.2f} ms")
    sys.exit(0 if result.termination in ("HALTED", "MAX_TICKS") else 1)


def cmd_hash(args):
    program = load_program(args.file)
    print(f"Program hash: {compute_hash(program)}")
    print(f"Representation hash: {compute_hash(program)}")


def main():
    parser = argparse.ArgumentParser(description="PHYSICAL v0.1 Interpreter")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_val = sub.add_parser("validate", help="Validar programa")
    p_val.add_argument("file", help="Archivo .physical.json")
    p_val.set_defaults(func=cmd_validate)

    p_run = sub.add_parser("run", help="Ejecutar programa")
    p_run.add_argument("file", help="Archivo .physical.json")
    p_run.add_argument("--input", "-i", action="append", help="Entrada: id=valor (JSON)")
    p_run.add_argument("--max-ticks", type=int, default=10000)
    p_run.add_argument("--json", action="store_true", help="Salida JSON completa")
    p_run.set_defaults(func=cmd_run)

    p_hash = sub.add_parser("hash", help="Hash del programa")
    p_hash.add_argument("file", help="Archivo .physical.json")
    p_hash.set_defaults(func=cmd_hash)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()