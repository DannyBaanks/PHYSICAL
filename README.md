# PHYSICAL v0.1 — Structural Computational Language

**Status**: Experimental — **Turing-complete (with `tape` component)**.

---

## 1. Qué es PHYSICAL

PHYSICAL es un lenguaje computacional donde **el programa no se escribe, se construye**.

Un programa PHYSICAL es un **grafo dirigido etiquetado** cuyos nodos son *componentes* con tipo, posición y estado, y cuyas aristas son *conexiones* con semántica explícita de flujo de datos.

La representación canónica es un objeto serializable (JSON) que describe la estructura. La semántica **emerge de la topología**, no de la sintaxis textual.

---

## 2. Formato de Representación (Canonical JSON)

```json
{
  "version": "0.1",
  "components": [
    { "id": "a", "type": "input", "position": [0, 0] },
    { "id": "b", "type": "constant", "value": 5, "position": [1, 0] },
    { "id": "c", "type": "add", "position": [2, 0] },
    { "id": "d", "type": "output", "position": [3, 0] }
  ],
  "connections": [
    { "from": "a", "to": "c", "port": "left" },
    { "from": "b", "to": "c", "port": "right" },
    { "from": "c", "to": "d" }
  ],
  "metadata": {
    "author": "...",
    "description": "..."
  }
}
```

### Componentes

```json
{
  "id": "string",           // único, [a-zA-Z0-9_]+
  "type": "string",         // tipo primitivo (ver §4)
  "position": [int, int],   // coordenadas (x, y) para layout/debug
  "value": any,             // opcional, para constantes, estado inicial, etc.
  "params": {}              // opcional, parámetros específicos del tipo
}
```

### Conexiones

```json
{
  "from": "string",         // id origen
  "to": "string",           // id destino
  "port": "string",         // opcional: puerto de entrada del destino
  "params": {}              // opcional: delay, weight, condition, etc.
}
```

---

## 3. Primitivas Mínimas (v0.1)

| Tipo | Entradas → Salidas | Descripción |
|------|-------------------|-------------|
| `input` | 0 → 1 | Fuente de datos externa |
| `output` | 1 → 0 | Sumidero; recoge valor final |
| `constant` | 0 → 1 | Emite `value` fijo |
| `dup` | 1 → 2 | Duplica valor (fan-out) |
| `merge` | 2 → 1 | Combina dos valores (suma) |
| `add` | 2 → 1 | Suma aritmética |
| `sub` | 2 → 1 | Resta (left - right) |
| `mul` | 2 → 1 | Multiplicación |
| `eq` | 2 → 1 | 1 si iguales, 0 si no |
| `lt` | 2 → 1 | 1 si left < right |
| `branch` | 3 → 1 | Si cond �� 0 → then, else else |
| `state` | 1 → 1 | Memoria: salida = estado anterior; estado ← entrada |
| `delay` | 1 → 1 | Retardo de 1 tick |
| `feedback` | 1 → 1 | Alias explícito de lazo de estado |

---

## 4. Semántica de Conexiones

### Puertos estándar

| Componente | Entradas | Salidas |
|------------|----------|---------|
| `input` | — | `out` |
| `output` | `in` | — |
| `constant` | — | `out` |
| `dup` | `in` | `out1`, `out2` |
| `merge`/`add`/`sub`/`mul`/`eq`/`lt` | `left`, `right` | `out` |
| `branch` | `cond`, `then`, `else` | `out` |
| `state`/`delay`/`feedback` | `in` | `out` |

### Reglas

1. **Salida → máx. 1 conexión** (fan-out via `dup` explícito)
2. **Entrada → exactamente 1 conexión** (fan-in via `merge`/`add`/etc explícito)
3. **Puertos por nombre**: `port` en conexión = puerto de entrada del destino
4. **Orden topológico**: ejecución en orden de dependencias

---

## 5. Modelo de Ejecución

### Ticks discretos

En cada tick:
1. **Entradas externas** se inyectan en componentes `input`
2. **Propagación**: valores fluyen siguiendo orden topológico
3. **Componentes con memoria** (`state`, `delay`, `feedback`) actualizan estado interno *después* de producir salida
4. **Salidas** se recogen de componentes `output`

### Estado interno

| Tipo | Estado | Inicialización | Actualización (fin de tick) |
|------|--------|----------------|----------------------------|
| `state` | 1 valor | `params.initial` o 0 | `state ← input` (solo si input �� None) |
| `delay` | 1 valor | `params.initial` o 0 | `state ← input` (solo si input �� None) |
| `feedback` | 1 valor | `params.initial` o 0 | `state ← input` (solo si input �� None) |

**Semántica**: `output_t = state_{t-1}`; `state_t = input_t` (si input �� None)

---

## 6. Validación Estructural

Antes de ejecutar, el validador verifica:

- IDs únicos
- Tipos conocidos
- Puertos válidos
- Grados de conexión (fan-in/fan-out)
- Alcanzabilidad (componentes huérfanos = warning)
- Ciclos sin memoria → `INVALID`

---

## 7. Ejemplos

### `examples/add_constant.physical.json`
```json
{
  "components": [
    {"id": "in", "type": "input"},
    {"id": "k", "type": "constant", "value": 5},
    {"id": "add", "type": "add"},
    {"id": "out", "type": "output"}
  ],
  "connections": [
    {"from": "in", "to": "add", "port": "left"},
    {"from": "k", "to": "add", "port": "right"},
    {"from": "add", "to": "out"}
  ]
}
```
Ejecución con `in=3` → `out=8`.

### `examples/branch.physical.json`
```json
{
  "components": [
    {"id": "in", "type": "input"},
    {"id": "threshold", "type": "constant", "value": 10},
    {"id": "cmp", "type": "lt"},
    {"id": "branch", "type": "branch"},
    {"id": "high", "type": "constant", "value": 100},
    {"id": "low", "type": "constant", "value": -100},
    {"id": "out", "type": "output"}
  ],
  "connections": [
    {"from": "in", "to": "cmp", "port": "left"},
    {"from": "threshold", "to": "cmp", "port": "right"},
    {"from": "cmp", "to": "branch", "port": "cond"},
    {"from": "high", "to": "branch", "port": "then"},
    {"from": "low", "to": "branch", "port": "else"},
    {"from": "branch", "to": "out"}
  ]
}
```
Si `in < 10` → `out=100`, else `out=-100`.

### `examples/counter.physical.json`
Contador con estado que incrementa en cada tick.

---

## 8. CLI

```bash
# Validar
python physical.py validate examples/add_constant.physical.json

# Ejecutar
python physical.py run examples/add_constant.physical.json --input in=3 --json

# Hash
python physical.py hash examples/add_constant.physical.json
```

---

## 9. Tests

```bash
python -m pytest tests/ -v
# 12 tests: validación, ejecución, determinismo, hashes, ciclos, etc.
```

---

## 10. Lo que NO está demostrado (v0.1)

| Propiedad | Estado |
|-----------|--------|
| Turing-completeness | **NOT ESTABLISHED** |
| Equivalencia con λ-cálculo | NO |
| Universalidad | NO |

Para Turing-completeness se requeriría construcción explícita de memoria ilimitada, transición condicional, y recursión/iteración no acotada mediante reducción de máquina de Turing o λ-cálculo. No se ha hecho en v0.1.

---

## 11. Arquitectura del Interpreter

```
interpreter/
├── loader.py      # Carga JSON → PhysicalProgram
├── validator.py   # Validación estructural
├── model.py       # Modelo semántico compilado (orden topológico, funciones exec)
├── executor.py    # Motor de ejecución (ticks, trace, evidence)
��── __init__.py    # API pública
```

---

## 12. Licencia

Dominio público / CC0. Hacer lo que quieras.