"""API REST "Tope mensual": registra depósitos de plata y bloquea los que pasan el límite del mes.

Solemne 3 - Taller de Programación II (Universidad San Sebastián).
Python + Flask + SQLite. Sin secretos en el código.
"""
import logging
import os
import re
import sqlite3
import threading
import time
from collections import deque
from datetime import date, datetime

from flask import Flask, g, jsonify, request
from werkzeug.exceptions import HTTPException

try:
    from zoneinfo import ZoneInfo

    TZ = ZoneInfo("America/Santiago")
except Exception:  # sin base de zonas horarias: se usa la hora del servidor
    TZ = None

# ---------------------------------------------------------------- configuración
DB_PATH = os.environ.get(
    "DB_PATH", os.path.join(os.path.dirname(os.path.abspath(__file__)), "datos.db")
)
MEDIOS = ("transferencia", "tarjeta", "efectivo", "otro")
MONTO_MIN, MONTO_MAX = 1, 1_000_000
LIMITE_MIN, LIMITE_MAX = 1_000, 1_000_000
LIMITE_PREDETERMINADO = 50_000
NOTA_MAX = 100
MAX_DEPOSITOS = 500
MAX_USUARIOS = 10
POR_PAGINA_MAX = 100
PETICIONES_POR_MINUTO = 60
ESCRITURAS_POR_MINUTO = 15
FECHA_MIN = date(2020, 1, 1)

USUARIO_RE = re.compile(r"[a-z0-9_-]{2,20}")
FECHA_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
MES_RE = re.compile(r"\d{4}-(0[1-9]|1[0-2])")
CAMPOS = {"usuario", "monto", "fecha", "medio", "nota"}
OBLIGATORIOS = ("usuario", "monto", "fecha", "medio")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 2048  # tope de tamaño del cuerpo (bytes)
app.json.ensure_ascii = False
app.json.sort_keys = False
logging.basicConfig(level=logging.INFO)


def hoy():
    return datetime.now(TZ).date()


# ---------------------------------------------------------------- base de datos
def conectar():
    conn = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    return conn


def get_db():
    if "db" not in g:
        g.db = conectar()
    return g.db


@app.teardown_appcontext
def cerrar_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    nueva = not os.path.exists(DB_PATH)
    conn = conectar()
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS depositos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            usuario TEXT NOT NULL,
            monto INTEGER NOT NULL,
            fecha TEXT NOT NULL,
            medio TEXT NOT NULL,
            nota TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS limites (
            usuario TEXT PRIMARY KEY,
            monto_maximo INTEGER NOT NULL,
            pendiente_monto INTEGER,
            pendiente_desde TEXT
        );
        """
    )
    if nueva:  # datos ficticios de ejemplo
        conn.executemany(
            "INSERT INTO depositos (usuario, monto, fecha, medio, nota) VALUES (?,?,?,?,?)",
            [
                ("integrante1", 15000, "2026-11-03", "transferencia", "Dato de ejemplo"),
                ("integrante2", 20000, "2026-11-05", "tarjeta", "Dato de ejemplo"),
                ("integrante1", 10000, "2026-11-12", "efectivo", "Dato de ejemplo"),
            ],
        )
        conn.executemany(
            "INSERT INTO limites (usuario, monto_maximo) VALUES (?,?)",
            [("integrante1", 30000), ("integrante2", 40000)],
        )
    conn.close()


class Transaccion:
    """BEGIN IMMEDIATE ... COMMIT/ROLLBACK, para que dos peticiones no se pisen."""

    def __init__(self, db):
        self.db = db

    def __enter__(self):
        self.db.execute("BEGIN IMMEDIATE")
        return self.db

    def __exit__(self, tipo, _valor, _tb):
        self.db.execute("COMMIT" if tipo is None else "ROLLBACK")
        return False


# ---------------------------------------------------------------- utilidades
def error(mensaje, codigo, **extra):
    resp = jsonify(error=mensaje, **extra)
    resp.status_code = codigo
    return resp


def clp(n):
    return "$" + f"{n:,}".replace(",", ".")


def leer_json():
    datos = request.get_json(silent=True)
    if not isinstance(datos, dict):
        return None, error(
            "El cuerpo debe ser un objeto JSON válido (con Content-Type: application/json).",
            400,
        )
    return datos, None


def mes_siguiente(mes):
    anio, m = int(mes[:4]), int(mes[5:7])
    return f"{anio + 1}-01" if m == 12 else f"{anio}-{m + 1:02d}"


def entero_param(nombre, defecto, minimo, maximo):
    valor = request.args.get(nombre)
    if valor is None:
        return defecto, None
    if not re.fullmatch(r"\d{1,6}", valor) or not minimo <= int(valor) <= maximo:
        return None, f"'{nombre}' debe ser un entero entre {minimo} y {maximo}."
    return int(valor), None


# ---------------------------------------------------------------- protección contra abuso
_lock = threading.Lock()
_visitas = {}


def ip_cliente():
    reenviada = request.headers.get("X-Forwarded-For")
    if reenviada:  # la última IP es la que agrega el proxy del servicio
        return reenviada.split(",")[-1].strip()[:64]
    return request.remote_addr or "desconocida"


def excede(tipo, ip, maximo):
    """Devuelve 0 si puede pasar, o los segundos que debe esperar."""
    ahora = time.time()
    with _lock:
        if len(_visitas) > 5000:
            _visitas.clear()
        cola = _visitas.setdefault((tipo, ip), deque())
        while cola and ahora - cola[0] > 60:
            cola.popleft()
        if len(cola) >= maximo:
            return int(60 - (ahora - cola[0])) + 1
        cola.append(ahora)
        return 0


@app.before_request
def limitar_peticiones():
    ip = ip_cliente()
    espera = excede("general", ip, PETICIONES_POR_MINUTO)
    if not espera and request.method in ("POST", "PUT", "PATCH", "DELETE"):
        espera = excede("escritura", ip, ESCRITURAS_POR_MINUTO)
    if espera:
        resp = error(
            "Demasiadas peticiones. Espera un momento e intenta de nuevo.",
            429,
            reintentar_en_segundos=espera,
        )
        resp.headers["Retry-After"] = str(espera)
        return resp
    return None


@app.after_request
def cabeceras(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.errorhandler(Exception)
def manejar_error(e):
    if isinstance(e, HTTPException):
        mensajes = {
            400: "Petición inválida.",
            404: "La ruta o el recurso no existe.",
            405: "Método no permitido en esta ruta.",
            413: "El cuerpo de la petición es demasiado grande (máximo 2 KB).",
        }
        resp = error(mensajes.get(e.code, e.name), e.code)
        if e.code == 405 and getattr(e, "valid_methods", None):
            resp.headers["Allow"] = ", ".join(e.valid_methods)
        return resp
    app.logger.exception("Error interno")  # el detalle queda solo en el log del servidor
    return error("Error interno del servidor.", 500)


# ---------------------------------------------------------------- validación
def validar_campos(datos, parcial):
    errores = []
    extra = set(datos) - CAMPOS
    if extra:
        errores.append("Campos no permitidos: " + ", ".join(sorted(str(c)[:30] for c in extra)) + ".")
    if not parcial:
        errores += [f"El campo '{c}' es obligatorio." for c in OBLIGATORIOS if c not in datos]

    if "usuario" in datos:
        u = datos["usuario"]
        if not isinstance(u, str) or not USUARIO_RE.fullmatch(u):
            errores.append(
                "'usuario' debe ser texto de 2 a 20 caracteres: minúsculas, números, guion o guion bajo."
            )
    if "monto" in datos:
        m = datos["monto"]
        if isinstance(m, float) and m.is_integer():
            m = datos["monto"] = int(m)
        if isinstance(m, bool) or not isinstance(m, int):
            errores.append("'monto' debe ser un número entero de pesos.")
        elif not MONTO_MIN <= m <= MONTO_MAX:
            errores.append(f"'monto' debe estar entre {MONTO_MIN} y {MONTO_MAX}.")
    if "fecha" in datos:
        f = datos["fecha"]
        if not isinstance(f, str) or not FECHA_RE.fullmatch(f):
            errores.append("'fecha' debe tener el formato AAAA-MM-DD.")
        else:
            try:
                d = date.fromisoformat(f)
            except ValueError:
                errores.append("'fecha' no es una fecha real.")
            else:
                if d > hoy():
                    errores.append("'fecha' no puede ser futura.")
                elif d < FECHA_MIN:
                    errores.append("'fecha' no puede ser anterior a 2020-01-01.")
    if "medio" in datos and datos["medio"] not in MEDIOS:
        errores.append("'medio' debe ser uno de: " + ", ".join(MEDIOS) + ".")
    if "nota" in datos:
        n = datos["nota"]
        if not isinstance(n, str) or len(n) > NOTA_MAX:
            errores.append(f"'nota' debe ser texto de hasta {NOTA_MAX} caracteres.")
    return errores


# ---------------------------------------------------------------- lógica del problema
def limite_de(db, usuario):
    """Límite mensual vigente. Los aumentos solo rigen desde el mes siguiente."""
    fila = db.execute("SELECT * FROM limites WHERE usuario = ?", (usuario,)).fetchone()
    if fila is None:
        return {
            "usuario": usuario,
            "monto_maximo": LIMITE_PREDETERMINADO,
            "aumento_pendiente": None,
            "predeterminado": True,
        }
    monto, pend_monto, pend_desde = (
        fila["monto_maximo"],
        fila["pendiente_monto"],
        fila["pendiente_desde"],
    )
    if pend_desde and pend_desde <= hoy().strftime("%Y-%m"):
        monto, pend_monto, pend_desde = pend_monto, None, None
    pendiente = {"monto": pend_monto, "rige_desde": pend_desde} if pend_desde else None
    return {
        "usuario": usuario,
        "monto_maximo": monto,
        "aumento_pendiente": pendiente,
        "predeterminado": False,
    }


def total_del_mes(db, usuario, mes, excluir_id=None):
    return db.execute(
        "SELECT COALESCE(SUM(monto), 0) FROM depositos "
        "WHERE usuario = ? AND substr(fecha, 1, 7) = ? AND id IS NOT ?",
        (usuario, mes, excluir_id),
    ).fetchone()[0]


def verificar_tope(db, usuario, fecha, monto, excluir_id=None):
    """Devuelve un mensaje de error si el depósito pasaría el límite del mes."""
    mes = fecha[:7]
    limite = limite_de(db, usuario)["monto_maximo"]
    usado = total_del_mes(db, usuario, mes, excluir_id)
    if usado + monto > limite:
        restante = max(limite - usado, 0)
        return (
            f"Límite mensual superado: en {mes} ya llevas {clp(usado)} de {clp(limite)} "
            f"y te quedan {clp(restante)}. El depósito no se registró."
        )
    return None


def verificar_registros(db):
    if db.execute("SELECT COUNT(*) FROM depositos").fetchone()[0] >= MAX_DEPOSITOS:
        return f"Se alcanzó el máximo de {MAX_DEPOSITOS} depósitos registrados."
    return None


def verificar_usuarios(db, usuario):
    conocidos = {
        r[0]
        for r in db.execute("SELECT usuario FROM depositos UNION SELECT usuario FROM limites")
    }
    if usuario not in conocidos and len(conocidos) >= MAX_USUARIOS:
        return f"Se alcanzó el máximo de {MAX_USUARIOS} usuarios."
    return None


# ---------------------------------------------------------------- rutas
@app.get("/")
def inicio():
    base = request.url_root.rstrip("/")
    rutas = [
        ("GET", "/", "Esta presentación de la API"),
        ("GET", "/depositos", "Lista depósitos (filtros: usuario, mes, medio, pagina, por_pagina)"),
        ("GET", "/depositos/{id}", "Obtiene un depósito"),
        ("POST", "/depositos", "Crea un depósito (se rechaza si pasa el límite mensual)"),
        ("PUT", "/depositos/{id}", "Reemplaza un depósito completo"),
        ("PATCH", "/depositos/{id}", "Modifica campos de un depósito"),
        ("DELETE", "/depositos/{id}", "Elimina un depósito"),
        ("GET", "/limites", "Lista los límites mensuales"),
        ("GET", "/limites/{usuario}", "Límite mensual de un usuario"),
        ("PUT", "/limites/{usuario}", "Define el límite (bajarlo rige ya; subirlo, desde el mes siguiente)"),
        ("GET", "/resumen?usuario={usuario}", "Cuánto lleva depositado en el mes, cuánto queda y alerta"),
    ]
    return jsonify(
        nombre="Tope mensual",
        descripcion=(
            "Registro de depósitos de plata con un límite mensual: si un depósito pasa el tope, "
            "la API lo rechaza. Datos de ejemplo ficticios."
        ),
        version="1.0",
        rutas=[{"metodo": m, "ruta": r, "descripcion": d} for m, r, d in rutas],
        ejemplos=[
            f"{base}/depositos",
            f"{base}/depositos/1",
            f"{base}/depositos?usuario=integrante1&mes=2026-11",
            f"{base}/resumen?usuario=integrante1&mes=2026-11",
        ],
    )


def fila_a_deposito(fila):
    return {k: fila[k] for k in ("id", "usuario", "monto", "fecha", "medio", "nota")}


@app.get("/depositos")
def listar_depositos():
    condiciones, params = [], []
    usuario = request.args.get("usuario")
    if usuario is not None:
        if not USUARIO_RE.fullmatch(usuario):
            return error("'usuario' no es válido.", 400)
        condiciones.append("usuario = ?")
        params.append(usuario)
    mes = request.args.get("mes")
    if mes is not None:
        if not MES_RE.fullmatch(mes):
            return error("'mes' debe tener el formato AAAA-MM.", 400)
        condiciones.append("substr(fecha, 1, 7) = ?")
        params.append(mes)
    medio = request.args.get("medio")
    if medio is not None:
        if medio not in MEDIOS:
            return error("'medio' debe ser uno de: " + ", ".join(MEDIOS) + ".", 400)
        condiciones.append("medio = ?")
        params.append(medio)
    pagina, msg = entero_param("pagina", 1, 1, 100000)
    if msg:
        return error(msg, 400)
    por_pagina, msg = entero_param("por_pagina", 50, 1, POR_PAGINA_MAX)
    if msg:
        return error(msg, 400)

    donde = (" WHERE " + " AND ".join(condiciones)) if condiciones else ""
    db = get_db()
    total = db.execute(f"SELECT COUNT(*) FROM depositos{donde}", params).fetchone()[0]
    filas = db.execute(
        f"SELECT * FROM depositos{donde} ORDER BY fecha DESC, id DESC LIMIT ? OFFSET ?",
        params + [por_pagina, (pagina - 1) * por_pagina],
    ).fetchall()
    return jsonify(
        total=total,
        pagina=pagina,
        por_pagina=por_pagina,
        resultados=[fila_a_deposito(f) for f in filas],
    )


@app.get("/depositos/<int:dep_id>")
def obtener_deposito(dep_id):
    fila = get_db().execute("SELECT * FROM depositos WHERE id = ?", (dep_id,)).fetchone()
    if fila is None:
        return error("El depósito no existe.", 404)
    return jsonify(fila_a_deposito(fila))


@app.post("/depositos")
def crear_deposito():
    datos, err = leer_json()
    if err:
        return err
    errores = validar_campos(datos, parcial=False)
    if errores:
        return error("Datos inválidos.", 400, detalles=errores)
    datos.setdefault("nota", "")
    db = get_db()
    with Transaccion(db):
        msg = (
            verificar_registros(db)
            or verificar_usuarios(db, datos["usuario"])
            or verificar_tope(db, datos["usuario"], datos["fecha"], datos["monto"])
        )
        if msg:
            return error(msg, 400)
        cur = db.execute(
            "INSERT INTO depositos (usuario, monto, fecha, medio, nota) VALUES (?,?,?,?,?)",
            (datos["usuario"], datos["monto"], datos["fecha"], datos["medio"], datos["nota"]),
        )
        nuevo_id = cur.lastrowid
    fila = db.execute("SELECT * FROM depositos WHERE id = ?", (nuevo_id,)).fetchone()
    resp = jsonify(fila_a_deposito(fila))
    resp.status_code = 201
    resp.headers["Location"] = f"/depositos/{nuevo_id}"
    return resp


def actualizar_deposito(dep_id, parcial):
    datos, err = leer_json()
    if err:
        return err
    if parcial and not datos:
        return error("Debes enviar al menos un campo para modificar.", 400)
    errores = validar_campos(datos, parcial=parcial)
    if errores:
        return error("Datos inválidos.", 400, detalles=errores)
    db = get_db()
    with Transaccion(db):
        actual = db.execute("SELECT * FROM depositos WHERE id = ?", (dep_id,)).fetchone()
        if actual is None:
            return error("El depósito no existe.", 404)
        nuevo = fila_a_deposito(actual)
        if not parcial:
            nuevo["nota"] = ""
        nuevo.update(datos)
        msg = verificar_usuarios(db, nuevo["usuario"]) or verificar_tope(
            db, nuevo["usuario"], nuevo["fecha"], nuevo["monto"], excluir_id=dep_id
        )
        if msg:
            return error(msg, 400)
        db.execute(
            "UPDATE depositos SET usuario=?, monto=?, fecha=?, medio=?, nota=? WHERE id=?",
            (nuevo["usuario"], nuevo["monto"], nuevo["fecha"], nuevo["medio"], nuevo["nota"], dep_id),
        )
    return jsonify(nuevo)


@app.put("/depositos/<int:dep_id>")
def reemplazar_deposito(dep_id):
    return actualizar_deposito(dep_id, parcial=False)


@app.patch("/depositos/<int:dep_id>")
def modificar_deposito(dep_id):
    return actualizar_deposito(dep_id, parcial=True)


@app.delete("/depositos/<int:dep_id>")
def eliminar_deposito(dep_id):
    db = get_db()
    with Transaccion(db):
        fila = db.execute("SELECT * FROM depositos WHERE id = ?", (dep_id,)).fetchone()
        if fila is None:
            return error("El depósito no existe.", 404)
        db.execute("DELETE FROM depositos WHERE id = ?", (dep_id,))
    return jsonify(mensaje="Depósito eliminado.", eliminado=fila_a_deposito(fila))


@app.get("/limites")
def listar_limites():
    db = get_db()
    usuarios = [r[0] for r in db.execute("SELECT usuario FROM limites ORDER BY usuario")]
    return jsonify(
        limite_predeterminado=LIMITE_PREDETERMINADO,
        resultados=[limite_de(db, u) for u in usuarios],
    )


@app.get("/limites/<usuario>")
def obtener_limite(usuario):
    if not USUARIO_RE.fullmatch(usuario):
        return error("'usuario' no es válido.", 400)
    return jsonify(limite_de(get_db(), usuario))


@app.put("/limites/<usuario>")
def definir_limite(usuario):
    if not USUARIO_RE.fullmatch(usuario):
        return error("'usuario' no es válido.", 400)
    datos, err = leer_json()
    if err:
        return err
    extra = set(datos) - {"monto_maximo"}
    nuevo = datos.get("monto_maximo")
    if isinstance(nuevo, float) and nuevo.is_integer():
        nuevo = int(nuevo)
    if extra or isinstance(nuevo, bool) or not isinstance(nuevo, int) or not LIMITE_MIN <= nuevo <= LIMITE_MAX:
        return error(
            "Envía solo 'monto_maximo': un entero entre "
            f"{LIMITE_MIN} y {LIMITE_MAX}.",
            400,
        )
    db = get_db()
    with Transaccion(db):
        msg = verificar_usuarios(db, usuario)
        if msg:
            return error(msg, 400)
        actual = limite_de(db, usuario)["monto_maximo"]
        if nuevo <= actual:
            base, pend_monto, pend_desde = nuevo, None, None
            mensaje = "Límite bajado: rige desde ahora."
        else:
            base = actual
            pend_monto = nuevo
            pend_desde = mes_siguiente(hoy().strftime("%Y-%m"))
            mensaje = f"Subir el límite rige desde {pend_desde}. Por ahora sigue en {clp(actual)}."
        db.execute(
            "INSERT INTO limites (usuario, monto_maximo, pendiente_monto, pendiente_desde) "
            "VALUES (?,?,?,?) ON CONFLICT(usuario) DO UPDATE SET "
            "monto_maximo=excluded.monto_maximo, pendiente_monto=excluded.pendiente_monto, "
            "pendiente_desde=excluded.pendiente_desde",
            (usuario, base, pend_monto, pend_desde),
        )
    resp = limite_de(db, usuario)
    resp["mensaje"] = mensaje
    return jsonify(resp)


@app.get("/resumen")
def resumen():
    usuario = request.args.get("usuario")
    if usuario is None:
        return error("El parámetro 'usuario' es obligatorio.", 400)
    if not USUARIO_RE.fullmatch(usuario):
        return error("'usuario' no es válido.", 400)
    mes = request.args.get("mes", hoy().strftime("%Y-%m"))
    if not MES_RE.fullmatch(mes):
        return error("'mes' debe tener el formato AAAA-MM.", 400)

    db = get_db()
    limite = limite_de(db, usuario)["monto_maximo"]
    usado = total_del_mes(db, usuario, mes)
    restante = max(limite - usado, 0)
    porcentaje = round(usado * 100 / limite, 1)
    if usado >= limite:
        estado, mensaje = "limite_alcanzado", "Llegaste al límite del mes: no se aceptan más depósitos."
    elif usado >= limite * 0.8:
        estado, mensaje = "cerca_del_limite", f"Cuidado: ya usaste el {porcentaje}% del límite."
    else:
        estado, mensaje = "ok", f"Vas bien: te quedan {clp(restante)} este mes."
    return jsonify(
        usuario=usuario,
        mes=mes,
        total_depositado=usado,
        limite_mensual=limite,
        restante=restante,
        porcentaje_usado=porcentaje,
        estado=estado,
        mensaje=mensaje,
    )


init_db()

if __name__ == "__main__":
    app.run(debug=False, port=5000)
