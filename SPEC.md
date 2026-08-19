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

### Campos obligatorios

| Campo | Tipo | Descripción |
|-------|------|-------------|
| `version` | string | Versión del formato ("0.1") |
| `components` | array | Lista de componentes |
| `connections` | array | Lista de conexiones |

### Componente

```json
{
  "id": "string",           // único, [a-zA-Z0-9_]+
  "type": "string",         // tipo primitivo (ver §4)
  "position": [int, int],   // coordenadas (x, y) para layout/debug
  "value": any,             // opcional, para constantes, estado inicial, etc.
  "params": {}              // opcional, parámetros específicos del tipo
}
```

### Conexión

```json
{
  "from": "string",         // id origen
  "to": "string",           // id destino
  "port": "string",         // opcional: "left"/"right"/"in"/"out"/custom
  "params": {}              // opcional: delay, weight, condition, etc.
}
```

---

## 3. Primitivas Mínimas (v0.1)

| Tipo | Aridad (entradas → salidas) | Descripción |
|------|----------------------------|-------------|
| `input` | 0 → 1 | Fuente de datos externa (se provee al ejecutar) |
| `output` | 1 → 0 | Sumidero; recoge valor final |
| `constant` | 0 → 1 | Emite `value` fijo |
| `dup` | 1 → 2 | Duplica valor (fan-out) |
| `merge` | 2 → 1 | Combina dos valores (suma por defecto) |
| `add` | 2 → 1 | Suma aritmética |
| `sub` | 2 → 1 | Resta (left - right) |
| `mul` | 2 → 1 | Multiplicación |
| `eq` | 2 → 1 | 1 si iguales, 0 si no |
| `lt` | 2 → 1 | 1 si left < right |
| `branch` | 3 → 1 | Si cond �� 0 → then, else else |
| `state` | 1 → 1 | Memoria: salida = estado anterior; estado ← entrada |
| `delay` | 1 → 1 | Retardo de 1 tick |
| `feedback` | 1 → 1 | Alias de `state` (semántica explícita de lazo) |
| `tape` | 3 → 2 | **Cinta de Turing ilimitada**: read/write/move |

**Nota**: `branch` consume 2 entradas: `cond` (puerto "cond") y `val` (puerto "val"). `dup` produce 2 salidas idénticas. `state`/`delay` son los únicos con memoria interna.

---

## 4. Semántica de Conexiones

### Puertos estándar

| Componente | Puertos de entrada | Puertos de salida |
|------------|-------------------|-------------------|
| `input` | — | `out` |
| `output` | `in` | — |
| `constant` | — | `out` |
| `dup` | `in` | `out1`, `out2` |
| `merge`/`add`/`sub`/`mul`/`eq`/`lt` | `left`, `right` | `out` |
| `branch` | `cond`, `val` | `out` |
| `state`/`delay`/`feedback` | `in` | `out` |

### Reglas de conexión

1. **Un puerto de salida → máximo una conexión** (fan-out via `dup` explícito)
2. **Un puerto de entrada → exactamente una conexión** (fan-in via `merge` explícito)
3. **Puertos por nombre**: `port` en conexión debe coincidir con puerto destino
4. **Orden topológico**: ejecución en orden de dependencias (ver §6)

---

## 5. Modelo de Ejecución

### Ticks discretos

La ejecución avanza en **ticks** (pasos discretos). En cada tick:

1. **Entradas externas** se inyectan en componentes `input`
2. **Propagación**: valores fluyen siguiendo orden topológico
3. **Componentes con memoria** (`state`, `delay`, `feedback`) actualizan su estado interno *después* de producir salida del tick actual
4. **Salidas** se recogen de componentes `output`

### Estado interno

| Tipo | Estado | Inicialización | Actualización (fin de tick) |
|------|--------|----------------|----------------------------|
| `state` | 1 valor | `params.initial` o 0 | `state ← input_value` |
| `delay` | 1 valor | `params.initial` o 0 | `state ← input_value` |
| `feedback` | 1 valor | `params.initial` o 0 | `state ← input_value` |

**Semántica**: `output_t = state_{t-1}`; `state_t = input_t`

### Terminación

El programa termina cuando:
- No hay más ticks solicitados (`max_ticks` alcanzado), O
- No hay componentes activos que puedan producir cambios (punto fijo), O
- Error de validación/ejecución

---

## 6. Validación Estructural (Pre-ejecución)

Antes de ejecutar, el validador verifica:

| Check | Error si |
|-------|----------|
| IDs únicos | `id` duplicado |
| Tipos conocidos | `type` no en tabla §3 |
| Puertos válidos | `port` no existe en tipo destino |
| Grado de entrada | Puerto de entrada sin conexión o con >1 |
| Grado de salida | Puerto de salida con >1 conexión (sin `dup`) |
| Componentes alcanzables | Nodos sin camino desde `input` ni a `output` |
| Ciclos sin memoria | Ciclo dirigido sin ningún `state`/`delay`/`feedback` |
| Entradas provistas | `input` sin valor externo al ejecutar |

**Resultado de validación**:
```json
{ "valid": true }  // o
{ "valid": false, "errors": ["..."] }
```

---

## 7. Comportamiento de Casos Especiales

| Situación | Comportamiento |
|-----------|----------------|
| Componente `output` sin conexión | `INVALID` (validación) |
| `branch` sin puerto `cond` | `INVALID` |
| `dup` sin conexión en una salida | Valor se descarta (warning) |
| Ciclo `A→B→A` sin `state`/`delay`/`feedback` | `INVALID` (validación) |
| Valor fuera de rango (ej. división por 0) | `ERROR` en ejecución, salida `NaN` |
| Componente desconectado (isla) | `UNUSED` (warning, no error) |

---

## 8. Evidencia de Ejecución (Output JSON)

```json
{
  "program_hash": "sha256...",
  "representation_hash": "sha256...",
  "input": { ... },
  "ticks": 10,
  "termination": "HALTED | MAX_TICKS | ERROR | INVALID",
  "output": { "output_id": value },
  "trace": [
    { "tick": 0, "component": "c", "output": 5 },
    { "tick": 1, "component": "c", "output": 7 }
  ],
  "errors": [],
  "warnings": ["Component 'x' unused"],
  "runtime_ms": 3
}
```

---

## 9. Ejemplo Canónico: `input + constant → output`

```json
{
  "version": "0.1",
  "components": [
    { "id": "in", "type": "input", "position": [0, 0] },
    { "id": "k", "type": "constant", "value": 5, "position": [1, 0] },
    { "id": "add", "type": "add", "position": [2, 0] },
    { "id": "out", "type": "output", "position": [3, 0] }
  ],
  "connections": [
    { "from": "in", "to": "add", "port": "left" },
    { "from": "k", "to": "add", "port": "right" },
    { "from": "add", "to": "out" }
  ]
}
```

Ejecución con `input = 3` → `output = 8`.

---

## 10. Lo que NO está demostrado (v0.1)

| Propiedad | Estado |
|-----------|--------|
| Turing-completeness | **NOT ESTABLISHED** |
| Equivalencia con λ-cálculo | NO |
| Universalidad | NO |
| Decidibilidad de terminación | NO (probable indecidible) |

**Para Turing-completeness se requeriría demostrar**: construcción explícita de memoria ilimitada, transición condicional, y recursión/iteración no acotada — mediante reducción de máquina de Turing o λ-cálculo. No se ha hecho en v0.1.

---

## 11. Extensiones Futuras (post-v0.1)

- Tipos de datos compuestos (tuplas, listas)
- Componentes paramétricos / polimórficos
- Composición jerárquica (sub-grafos como componentes)
- Ejecución paralela real (multi-thread)
- Verificación formal (model checking)
- Compilador desde DSL textual