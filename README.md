# Tope mensual · API REST para no pasarnos del límite de plata

> ## 🔗 Cómo acceder a la API
>
> **URL base:** <https://dnger214.pythonanywhere.com/>
> **Publicada en:** PythonAnywhere (HTTPS, sin contraseña ni inicio de sesión).
>
> Pega cualquiera de estas URL en la barra de direcciones del navegador:
>
> | Qué muestra | URL |
> |---|---|
> | Presentación de la API y sus rutas | <https://dnger214.pythonanywhere.com/> |
> | Listado de depósitos | <https://dnger214.pythonanywhere.com/depositos> |
> | Un depósito | <https://dnger214.pythonanywhere.com/depositos/1> |
> | Filtro por usuario y mes | <https://dnger214.pythonanywhere.com/depositos?usuario=integrante1&mes=2026-11> |
> | Resumen del mes con alerta | <https://dnger214.pythonanywhere.com/resumen?usuario=integrante1&mes=2026-11> |
> | Límite mensual de un usuario | <https://dnger214.pythonanywhere.com/limites/integrante1> |
>
> Los métodos `POST`, `PUT`, `PATCH` y `DELETE` se prueban con los [ejemplos de uso](#ejemplos-de-uso).
> Todos los datos de la API son **ficticios**.

## Integrantes

| Nombre completo | Sección |
|---|---|
| José Tomás Cartes Urra | INGEB001 |
| Maximiliano Pablo Herrera Torres | INGEB001 |

Taller de Programación II · Universidad San Sebastián · Solemne 3.

## El problema

1. **¿Cuál es el problema?** Nos pasa muy seguido, casi todas las semanas: empezamos a ver apuestas que creemos que podemos ganar y metemos dinero. Como depositamos sin medir cuánto llevamos, terminamos quedándonos sin plata para comer.
2. **¿A quién afecta?** A nosotros dos, los integrantes del grupo.
3. **¿Qué datos hay que guardar o consultar?** Cada depósito de plata (quién, cuánto, cuándo y por qué medio) y el tope mensual que cada uno se fija. Con eso se calcula cuánto llevamos depositado en el mes y cuánto nos queda.
4. **¿Por qué una API?** Funciona como los límites de depósito de las plataformas de apuestas, pero puesto por nosotros mismos: antes de depositar, una planilla, una app o una página web consulta la API; si el depósito pasa el tope del mes, la API lo rechaza y no lo registra. La API no puede bloquear una casa de apuestas real: es una herramienta de autocontrol que nos obliga a registrar cada depósito y a ver el límite antes de hacerlo.

## Recurso y campos

### `depositos`

| Campo | Tipo | Reglas de validación |
|---|---|---|
| `id` | entero | Lo asigna la API. |
| `usuario` | texto | Obligatorio. 2 a 20 caracteres: minúsculas, números, `-` o `_`. |
| `monto` | número entero (pesos) | Obligatorio. Entre 1 y 1.000.000. |
| `fecha` | fecha `AAAA-MM-DD` | Obligatoria. Fecha real, no futura y desde 2020-01-01. |
| `medio` | categoría | Obligatorio. `transferencia`, `tarjeta`, `efectivo` u `otro`. |
| `nota` | texto | Opcional. Hasta 100 caracteres. |

### `limites` (un tope mensual por usuario)

| Campo | Tipo | Reglas |
|---|---|---|
| `usuario` | texto | Igual que arriba. |
| `monto_maximo` | número entero | Entre 1.000 y 1.000.000. Si no se define, el límite es **$50.000**. |

**Regla clave:** bajar el límite rige de inmediato; **subirlo recién rige desde el mes siguiente**. Así no sirve "subir el tope" justo cuando uno quiere seguir depositando.

## Endpoints

| Método | Ruta | Qué hace | Código esperado |
|---|---|---|---|
| GET | `/` | Presenta la API y lista sus rutas | 200 |
| GET | `/depositos` | Lista depósitos. Filtros: `usuario`, `mes` (`AAAA-MM`), `medio`, `pagina`, `por_pagina` | 200 · 400 |
| GET | `/depositos/{id}` | Obtiene un depósito | 200 · 404 |
| POST | `/depositos` | Crea un depósito; lo rechaza si pasa el límite del mes | 201 · 400 |
| PUT | `/depositos/{id}` | Reemplaza el depósito completo | 200 · 400 · 404 |
| PATCH | `/depositos/{id}` | Modifica solo los campos enviados | 200 · 400 · 404 |
| DELETE | `/depositos/{id}` | Elimina un depósito | 200 · 404 |
| GET | `/limites` | Lista los límites definidos | 200 |
| GET | `/limites/{usuario}` | Límite mensual vigente de un usuario | 200 · 400 |
| PUT | `/limites/{usuario}` | Define el límite (bajar rige ya; subir, desde el mes siguiente) | 200 · 400 |
| GET | `/resumen?usuario=…&mes=…` | Total del mes, restante, porcentaje usado y alerta | 200 · 400 |

Cualquier otro método en una ruta existente responde **405**; una ruta inexistente, **404**; pasarse del límite de peticiones, **429**.

### Lógica propia del problema

- **Tope mensual:** `POST`, `PUT` y `PATCH` de depósitos suman lo depositado por ese usuario en el mes y rechazan (400) lo que supere el límite.
- **Alerta en `/resumen`:** `estado` es `ok`, `cerca_del_limite` (desde el 80 %) o `limite_alcanzado`.
- **Filtros** por usuario, mes y medio, con paginación.

## Ejemplos de uso

Los ejemplos usan la URL pública de la API. Requieren `pip install requests`.

```python
import requests
BASE = "https://dnger214.pythonanywhere.com"
```

**GET: listar con filtros** → `200`

```python
r = requests.get(f"{BASE}/depositos", params={"usuario": "integrante1", "mes": "2026-11"})
print(r.status_code, r.json())
```
```json
{
  "total": 2, "pagina": 1, "por_pagina": 50,
  "resultados": [
    {"id": 3, "usuario": "integrante1", "monto": 10000, "fecha": "2026-11-12", "medio": "efectivo", "nota": "Dato de ejemplo"},
    {"id": 1, "usuario": "integrante1", "monto": 15000, "fecha": "2026-11-03", "medio": "transferencia", "nota": "Dato de ejemplo"}
  ]
}
```

**GET: obtener uno** → `200` (`404` si no existe)

```python
r = requests.get(f"{BASE}/depositos/1")
print(r.status_code, r.json())
```
```json
{"id": 1, "usuario": "integrante1", "monto": 15000, "fecha": "2026-11-03", "medio": "transferencia", "nota": "Dato de ejemplo"}
```

**POST: crear** → `201`

```python
r = requests.post(f"{BASE}/depositos", json={
    "usuario": "integrante2", "monto": 5000, "fecha": "2026-11-20",
    "medio": "efectivo", "nota": "Ejemplo ficticio"})
print(r.status_code, r.json())
```
```json
{"id": 4, "usuario": "integrante2", "monto": 5000, "fecha": "2026-11-20", "medio": "efectivo", "nota": "Ejemplo ficticio"}
```

**POST: depósito bloqueado por pasar el límite** → `400`

```python
r = requests.post(f"{BASE}/depositos", json={
    "usuario": "integrante1", "monto": 8000, "fecha": "2026-11-20", "medio": "tarjeta"})
print(r.status_code, r.json())
```
```json
{"error": "Límite mensual superado: en 2026-11 ya llevas $25.000 de $30.000 y te quedan $5.000. El depósito no se registró."}
```

**POST: datos inválidos** → `400`

```python
r = requests.post(f"{BASE}/depositos", json={
    "usuario": "integrante1", "monto": "mucho", "fecha": "20-11-2026", "medio": "cheque"})
print(r.status_code, r.json())
```
```json
{"error": "Datos inválidos.", "detalles": [
  "'monto' debe ser un número entero de pesos.",
  "'fecha' debe tener el formato AAAA-MM-DD.",
  "'medio' debe ser uno de: transferencia, tarjeta, efectivo, otro."]}
```

**PUT: reemplazar** (usa el `id` devuelto por el POST) → `200`

```python
r = requests.put(f"{BASE}/depositos/4", json={
    "usuario": "integrante2", "monto": 6000, "fecha": "2026-11-20",
    "medio": "transferencia", "nota": "Corregido con PUT"})
print(r.status_code, r.json())
```
```json
{"id": 4, "usuario": "integrante2", "monto": 6000, "fecha": "2026-11-20", "medio": "transferencia", "nota": "Corregido con PUT"}
```

**PATCH: modificar parcialmente** → `200`

```python
r = requests.patch(f"{BASE}/depositos/4", json={"nota": "Ajustado con PATCH"})
print(r.status_code, r.json())
```
```json
{"id": 4, "usuario": "integrante2", "monto": 6000, "fecha": "2026-11-20", "medio": "transferencia", "nota": "Ajustado con PATCH"}
```

**DELETE: eliminar** → `200` (`404` si ya no existe)

```python
r = requests.delete(f"{BASE}/depositos/4")
print(r.status_code, r.json())
```
```json
{"mensaje": "Depósito eliminado.", "eliminado": {"id": 4, "usuario": "integrante2", "monto": 6000, "fecha": "2026-11-20", "medio": "transferencia", "nota": "Ajustado con PATCH"}}
```

**GET: resumen del mes con alerta** → `200`

```python
r = requests.get(f"{BASE}/resumen", params={"usuario": "integrante1", "mes": "2026-11"})
print(r.status_code, r.json())
```
```json
{"usuario": "integrante1", "mes": "2026-11", "total_depositado": 25000, "limite_mensual": 30000,
 "restante": 5000, "porcentaje_usado": 83.3, "estado": "cerca_del_limite",
 "mensaje": "Cuidado: ya usaste el 83.3% del límite."}
```

**PUT: bajar el límite** (rige ya) → `200`

```python
r = requests.put(f"{BASE}/limites/ejemplo", json={"monto_maximo": 20000})
print(r.status_code, r.json())
```
```json
{"usuario": "ejemplo", "monto_maximo": 20000, "aumento_pendiente": null, "predeterminado": false,
 "mensaje": "Límite bajado: rige desde ahora."}
```

**PUT: subir el límite** (rige desde el mes siguiente) → `200`

```python
r = requests.put(f"{BASE}/limites/ejemplo", json={"monto_maximo": 90000})
print(r.status_code, r.json())
```
```json
{"usuario": "ejemplo", "monto_maximo": 20000, "aumento_pendiente": {"monto": 90000, "rige_desde": "2026-12"},
 "predeterminado": false, "mensaje": "Subir el límite rige desde 2026-12. Por ahora sigue en $20.000."}
```

**Con curl** (Linux, macOS o Git Bash):

```bash
curl -X POST https://dnger214.pythonanywhere.com/depositos \
  -H "Content-Type: application/json" \
  -d '{"usuario":"integrante2","monto":5000,"fecha":"2026-11-20","medio":"efectivo"}'
```

## Seguridad

| Protección | Cómo está implementada | Por qué |
|---|---|---|
| Límite de peticiones | 60 por minuto por IP y 15 escrituras por minuto por IP; responde **429** con `Retry-After` | La API es pública: evita que alguien la sature. |
| Topes de datos | Cuerpo máximo de 2 KB, notas de 100 caracteres, montos entre 1 y 1.000.000, máximo 500 depósitos y 10 usuarios, páginas de hasta 100 resultados | Nadie puede llenar la base de datos. |
| Validación | Tipos, rangos, formatos y campos desconocidos se rechazan con **400** y un mensaje claro | Solo entran datos coherentes. |
| Errores sin detalles internos | Los fallos inesperados responden un mensaje genérico (500); el detalle queda solo en el log del servidor | No se filtra información del servidor. |
| Consultas parametrizadas | Todo el SQL usa parámetros (`?`) | Evita inyección SQL. |
| Transacciones | `BEGIN IMMEDIATE` al escribir | Dos peticiones a la vez no pueden saltarse el tope. |
| Sin secretos | El código no usa claves ni tokens; la ruta de la base se puede cambiar con la variable de entorno `DB_PATH` | Nada sensible en el repositorio. |
| Datos ficticios | Los datos de ejemplo no representan personas reales | El repositorio y la API son públicos. |

## Cómo ejecutarla

### En tu computador

```bash
git clone https://github.com/josetomascartesurra21-web/tope-mensual-api.git
cd tope-mensual-api
python -m venv .venv
source .venv/bin/activate        # en Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py                    # queda en http://127.0.0.1:5000/
python -m unittest discover -s tests -v   # pruebas
```

### Publicarla en PythonAnywhere

1. Crea una cuenta gratuita en <https://www.pythonanywhere.com/> (el nombre de usuario define la URL: `https://dnger214.pythonanywhere.com`).
2. En **Consoles → Bash**: `git clone <URL del repositorio>` y luego, dentro de la carpeta, `pip install --user -r requirements.txt`.
3. En **Web → Add a new web app → Manual configuration** (elige la versión de Python 3 más reciente disponible).
4. En la pestaña Web, edita el archivo WSGI y déjalo así (ajusta el nombre de la carpeta si usaste otro):
   ```python
   import sys
   ruta = "/home/dnger214/solemne3-api"
   if ruta not in sys.path:
       sys.path.insert(0, ruta)
   from app import app as application
   ```
5. Pulsa **Reload** y abre `https://dnger214.pythonanywhere.com/`.
6. Mientras esté en uso, pulsa de vez en cuando el botón **Run until 3 months from today** de la pestaña Web para que la aplicación no expire.

La base de datos (`datos.db`) se crea sola en la primera ejecución, con datos ficticios de ejemplo, y persiste en el disco de PythonAnywhere.

### Estructura del repositorio

```
.
├── app.py              # API (rutas, validación, límite mensual, protección contra abuso)
├── wsgi.py             # punto de entrada para el servidor
├── requirements.txt    # dependencias (Flask)
├── tests/
│   └── test_api.py     # pruebas automáticas
├── .gitignore
└── README.md
```
