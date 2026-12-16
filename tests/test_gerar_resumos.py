"""Testes de gerar_resumos.py: público-alvo, pendentes/vencidos e persistência em resumos.json."""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent.parent))
import db  # noqa: E402
import gerar_resumos as gr  # noqa: E402
import resumo  # noqa: E402
from test_app import linha, prep  # noqa: E402

PERFIL = {"o_que_faz": "Faz X.", "onde_atua": "Brasil.", "como_atua": "Vende Y.", "diferenciais": ["Z"],
          "vs_setor": "ROE acima da mediana.", "pontos_fortes": ["A"], "pontos_fracos": ["B"]}


def df_teste():
    df = prep(
        linha(ticker="SOCI3"),                       # passa no Filtro Sócio
        linha(ticker="CONS4", roe=5.0),              # não passa, mas selo 5
        linha(ticker="BBDC3", roe=5.0),              # extra fixo
        linha(ticker="FAVO3", roe=5.0),              # favorita
        linha(ticker="NADA3", roe=5.0),              # fora de tudo
        linha(ticker="B3SA3"),                       # ON com dígito: passa
    )
    df["selo_ok"] = [5, 5, np.nan, 1, 2, 4]
    df["selo_n"] = 5
    return df


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.orig = db.DB_PATH
        db.DB_PATH = Path(self.tmp.name) / "t.db"
        self.json = Path(self.tmp.name) / "resumos.json"

    def tearDown(self):
        db.DB_PATH = self.orig
        self.tmp.cleanup()


class TestPublico(Base):
    def test_uniao_sem_repetir(self):
        alvo = gr.publico_alvo(df_teste(), favoritas=["FAVO3", "SOCI3", "INEXISTENTE3"])
        self.assertEqual(alvo, ["SOCI3", "B3SA3", "CONS4", "FAVO3", "BBDC3"])

    def test_extras_constante(self):
        self.assertIn("BBDC3", gr.TICKERS_EXTRAS)
        self.assertEqual(gr.DIAS_VALIDADE_RESUMO, 90)

    def test_vencido(self):
        hoje = datetime(2026, 12, 5)
        novo = {**PERFIL, "_gerado_em": (hoje - timedelta(days=10)).isoformat()}
        velho = {**PERFIL, "_gerado_em": (hoje - timedelta(days=91)).isoformat()}
        antigo = {"o_que_faz": "X", "diferenciais": [], "pontos_fortes": [], "pontos_fracos": [],
                  "_gerado_em": hoje.isoformat()}
        self.assertFalse(gr.vencido(novo, hoje))
        self.assertTrue(gr.vencido(velho, hoje))
        self.assertTrue(gr.vencido(antigo, hoje))  # sem os campos novos
        self.assertTrue(gr.vencido(None, hoje))

    def test_pendentes_some_apos_salvar(self):
        df = df_teste()
        self.assertIn("BBDC3", gr.pendentes(df, favoritas=[]))
        gr.salvar({"BBDC3": PERFIL}, self.json)
        self.assertNotIn("BBDC3", gr.pendentes(df, favoritas=[]))

    def test_dados_para_resumo(self):
        d = gr.dados_para_resumo(df_teste(), "SOCI3")
        for k in ("ticker", "empresa", "tipo", "setor", "subsetor", "indicadores", "selo_consistencia"):
            self.assertIn(k, d)
        self.assertIn("mediana_setor", d["indicadores"]["ROE (%)"])
        self.assertIn("percentil_setor", d["indicadores"]["ROE (%)"])


class TestPersistencia(Base):
    def test_salvar_grava_banco_e_json(self):
        gr.salvar({"wege3": PERFIL}, self.json)
        p = db.ler_perfil("WEGE3")
        self.assertEqual(p["vs_setor"], "ROE acima da mediana.")
        self.assertEqual(p["_modelo"], "claude-opus-5-5")
        j = json.loads(self.json.read_text(encoding="utf-8"))
        self.assertEqual(j["WEGE3"]["perfil"], resumo.normalizar(PERFIL))
        self.assertEqual(j["WEGE3"]["modelo"], "claude-opus-5-5")
        self.assertIn("gerado_em", j["WEGE3"])

    def test_lote_invalido_nao_salva_nada(self):
        incompleto = {k: v for k, v in PERFIL.items() if k != "vs_setor"}
        with self.assertRaisesRegex(ValueError, "vs_setor"):
            gr.salvar({"WEGE3": PERFIL, "ITUB3": incompleto}, self.json)
        self.assertIsNone(db.ler_perfil("WEGE3"))
        self.assertFalse(self.json.exists())

    def test_importar_json_preserva_data(self):
        em = "2026-11-20T10:00:00"
        gr.gravar_json({"WEGE3": {"perfil": PERFIL, "gerado_em": em, "modelo": "m"}}, self.json)
        self.assertEqual(gr.importar_json(self.json), 1)
        self.assertEqual(db.ler_perfil("WEGE3")["_gerado_em"], em)
        self.assertEqual(gr.importar_json(self.json), 0)  # já está no banco: não reimporta


if __name__ == "__main__":
    unittest.main()
