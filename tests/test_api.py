import os
import sys
import tempfile
import unittest

_dir = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(_dir, "test.db")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as api  # noqa: E402


class PruebasAPI(unittest.TestCase):
    def setUp(self):
        if os.path.exists(api.DB_PATH):
            os.remove(api.DB_PATH)
        api.init_db()
        api._visitas.clear()
        self.c = api.app.test_client()
        self.hoy = api.hoy().isoformat()

    def nuevo(self, **kw):
        datos = {"usuario": "tester", "monto": 10000, "fecha": self.hoy, "medio": "tarjeta"}
        datos.update(kw)
        return self.c.post("/depositos", json=datos)

    def test_inicio_y_listado(self):
        self.assertEqual(self.c.get("/").status_code, 200)
        r = self.c.get("/depositos")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["total"], 3)
        self.assertEqual(self.c.get("/depositos?usuario=integrante1").get_json()["total"], 2)

    def test_obtener_uno_y_404(self):
        self.assertEqual(self.c.get("/depositos/1").status_code, 200)
        self.assertEqual(self.c.get("/depositos/9999").status_code, 404)
        self.assertEqual(self.c.get("/no-existe").status_code, 404)

    def test_crear_201(self):
        r = self.nuevo()
        self.assertEqual(r.status_code, 201)
        self.assertIn("Location", r.headers)

    def test_validacion_400(self):
        self.assertEqual(self.c.post("/depositos", json={"usuario": "tester"}).status_code, 400)
        self.assertEqual(self.nuevo(monto="mucho").status_code, 400)
        self.assertEqual(self.nuevo(monto=0).status_code, 400)
        self.assertEqual(self.nuevo(fecha="2031-01-01").status_code, 400)
        self.assertEqual(self.nuevo(medio="cheque").status_code, 400)
        self.assertEqual(self.nuevo(nota="x" * 101).status_code, 400)
        self.assertEqual(self.nuevo(extra=1).status_code, 400)
        self.assertEqual(self.c.post("/depositos", data="no es json").status_code, 400)

    def test_bloquea_al_pasar_el_limite(self):
        self.assertEqual(self.nuevo(monto=40000).status_code, 201)
        r = self.nuevo(monto=20000)  # límite predeterminado: 50.000
        self.assertEqual(r.status_code, 400)
        self.assertIn("Límite mensual superado", r.get_json()["error"])
        self.assertEqual(self.c.get("/depositos?usuario=tester").get_json()["total"], 1)

    def test_put_patch_delete(self):
        completo = {"usuario": "tester", "monto": 5000, "fecha": self.hoy, "medio": "efectivo"}
        self.assertEqual(self.c.put("/depositos/1", json=completo).status_code, 200)
        self.assertEqual(self.c.put("/depositos/1", json={"monto": 1}).status_code, 400)
        self.assertEqual(self.c.patch("/depositos/1", json={"nota": "ajustado"}).status_code, 200)
        self.assertEqual(self.c.patch("/depositos/1", json={}).status_code, 400)
        self.assertEqual(self.c.patch("/depositos/9999", json={"nota": "x"}).status_code, 404)
        self.assertEqual(self.c.delete("/depositos/1").status_code, 200)
        self.assertEqual(self.c.delete("/depositos/1").status_code, 404)

    def test_metodo_no_permitido_405(self):
        self.assertEqual(self.c.put("/depositos", json={}).status_code, 405)
        self.assertEqual(self.c.delete("/").status_code, 405)

    def test_limite_bajar_y_subir(self):
        r = self.c.put("/limites/tester", json={"monto_maximo": 20000})
        self.assertEqual(r.get_json()["monto_maximo"], 20000)
        r = self.c.put("/limites/tester", json={"monto_maximo": 90000})
        self.assertEqual(r.get_json()["monto_maximo"], 20000)  # el aumento no rige hoy
        self.assertIsNotNone(r.get_json()["aumento_pendiente"])
        self.assertEqual(self.nuevo(monto=25000).status_code, 400)
        self.assertEqual(self.c.put("/limites/tester", json={"monto_maximo": 5}).status_code, 400)

    def test_resumen(self):
        r = self.c.get("/resumen?usuario=integrante1&mes=2026-11")
        j = r.get_json()
        self.assertEqual(j["total_depositado"], 25000)
        self.assertEqual(j["limite_mensual"], 30000)
        self.assertEqual(j["estado"], "cerca_del_limite")
        self.assertEqual(self.c.get("/resumen").status_code, 400)

    def test_limite_de_peticiones_429(self):
        codigos = [self.c.get("/").status_code for _ in range(api.PETICIONES_POR_MINUTO + 1)]
        self.assertEqual(codigos[-1], 429)

    def test_tope_de_registros(self):
        original = api.MAX_DEPOSITOS
        api.MAX_DEPOSITOS = 3
        try:
            self.assertEqual(self.nuevo().status_code, 400)
        finally:
            api.MAX_DEPOSITOS = original


if __name__ == "__main__":
    unittest.main()
