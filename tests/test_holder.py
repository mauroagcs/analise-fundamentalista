"""Testes do Filtro Holder, do padrão de ação ON e do formato novo do resumo."""
import json
import math
import re
import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))
import cvm  # noqa: E402
import db  # noqa: E402
import holder  # noqa: E402
import regras  # noqa: E402
import resumo  # noqa: E402
from test_app import linha, prep  # noqa: E402


def hist(n=10, receita=1000.0, cresc=0.10, ebit=200.0, da=50.0, rf=-20.0, fco=230.0, capex=80.0,
         dividendos=40.0, lucro=100.0, divida=300.0, caixa=100.0):
    anos = range(2016, 2016 + n)
    f = [(1 + cresc) ** i for i in range(n)]
    return cvm.indicadores_anuais(pd.DataFrame({
        "ano": anos, "receita": [receita * x for x in f], "lucro": [lucro * x for x in f], "lucro_ctrl": [None] * n,
        "patrimonio": [1000.0] * n, "patrimonio_ctrl": [1000.0] * n, "divida_bruta": [divida] * n,
        "caixa": [caixa] * n, "ebit": [ebit * x for x in f], "da": [da * x for x in f],
        "resultado_fin": [rf] * n, "fco": [fco * x for x in f], "capex": [capex] * n,
        "dividendos": [dividendos * x for x in f]}))


def testes(h, fin=False):
    r = holder.avaliar(h, fin)
    return {nome: ok for nome, ok, _ in r["testes"]}, r


class TestPadraoON(unittest.TestCase):
    def test_tickers(self):
        for t in ("B3SA3", "PETR3", "WEGE3", "ITUB3"):
            self.assertTrue(re.fullmatch(regras.PADRAO_ON, t), t)
            self.assertTrue(holder.eh_on(t))
        for t in ("ITUB11", "AAPL34", "BBDC4", "TAEE11", "B3SA4"):
            self.assertFalse(re.fullmatch(regras.PADRAO_ON, t), t)
            self.assertFalse(holder.eh_on(t))

    def test_filtro_socio_aceita_b3sa3(self):
        df = prep(linha(ticker="B3SA3"), linha(ticker="ITUB11"), linha(ticker="AAPL34"))
        c = regras.criterios_socio(df)["ON (final 3)"].tolist()
        self.assertEqual(c, [True, False, False])


class TestSeriesHolder(unittest.TestCase):
    def test_rf_ebitda_capex_fco(self):
        h = hist(n=3, rf=-50.0)
        self.assertAlmostEqual(h["rf_ebitda"].iloc[0], 20.0)        # 50 / (200 + 50)
        self.assertAlmostEqual(h["capex_fco"].iloc[0], 80 / 230 * 100)
        self.assertLess(hist(n=3, rf=30.0)["rf_ebitda"].iloc[0], 0)  # receita financeira líquida


class TestLucroControladorZerado(unittest.TestCase):
    def test_zero_com_lucro_vira_lucro_total(self):
        h = cvm.indicadores_anuais(pd.DataFrame({"ano": [2024, 2025], "receita": [100.0, 100.0], "lucro": [10.0, 0.0],
                                                 "lucro_ctrl": [0.0, 0.0], "patrimonio": [50.0, 50.0],
                                                 "patrimonio_ctrl": [50.0, 50.0], "divida_bruta": [0.0, 0.0],
                                                 "caixa": [0.0, 0.0]}))
        self.assertAlmostEqual(h["roe"].iloc[0], 20.0)
        self.assertEqual(h["lucro_ctrl"].iloc[1], 0.0)   # sem lucro nenhum, zero é zero


class TestSeloHolder(unittest.TestCase):
    def test_exemplar(self):
        t, r = testes(hist())
        self.assertTrue(all(t.values()), t)
        self.assertEqual((r["selo_ok"], r["selo_n"]), (5, 5))
        self.assertEqual(r["tipo"], "rapido")                       # payout 40%
        u = hist().tail(5)
        self.assertAlmostEqual(r["rf_ebitda_5a"], (-u["resultado_fin"]).sum() / u["ebitda"].sum() * 100)

    def test_cresce_abaixo_da_inflacao(self):
        t, _ = testes(hist(cresc=0.02))
        self.assertFalse(t["Receita acima da inflação"])
        self.assertFalse(t["EBITDA acima da inflação"])

    def test_juros_altos_e_divida(self):
        t, _ = testes(hist(rf=-150.0, divida=2500.0, caixa=0.0, cresc=0.0))
        self.assertFalse(t["Juros sob controle"])
        self.assertFalse(t["Dívida até 4x EBITDA"])

    def test_caixa_operacional_negativo(self):
        self.assertFalse(testes(hist(fco=-10.0))[0]["Caixa operacional positivo"])

    def test_banco_fica_de_fora(self):
        t, r = testes(hist(), fin=True)
        self.assertTrue(all(v is None for v in t.values()))
        self.assertEqual(r["selo_n"], 0)

    def test_tipos(self):
        self.assertEqual(holder.avaliar(hist(dividendos=90.0), False)["tipo"], "dividendos")
        self.assertEqual(holder.avaliar(hist(dividendos=60.0), False)["tipo"], "moderado")
        self.assertEqual(holder.avaliar(hist(dividendos=10.0), False)["tipo"], "acelerado")
        self.assertEqual(holder.avaliar(hist(lucro=-10.0), False)["tipo"], "turnaround")
        self.assertIn("dívida", holder.avaliar(hist(capex=500.0), False)["capex_frase"])
        self.assertIn("madura", holder.avaliar(hist(capex=5.0, fco=230.0, cresc=0.0), False)["capex_frase"])

    def test_selo_em_queda(self):
        h = hist()
        h.loc[h.index[-2:], ["fco", "resultado_fin"]] = [-5.0, -10_000.0]   # 2 anos ruins: cai de 5 para 3
        h = cvm.indicadores_anuais(h)
        r = holder.avaliar(h, False)
        self.assertLess(r["selo_ok"], r["selo_ant"])


class TestFiltroHolder(unittest.TestCase):
    def df(self, **kw):
        base = dict(controle=None, rf_ebitda_5a=10.0)
        base.update(kw)
        d = prep(linha(ticker=kw.pop("ticker", "TESV3"), setor=kw.pop("setor", "Máquinas e Equipamentos")))
        for k, v in base.items():
            if k not in ("ticker", "setor"):
                d[k] = v
        return d

    def test_passa(self):
        self.assertTrue(holder.passa(self.df()).iloc[0])

    def test_eliminatorios(self):
        self.assertFalse(holder.passa(self.df(ticker="TESV4")).iloc[0])
        self.assertFalse(holder.passa(self.df(controle="estatal")).iloc[0])
        self.assertFalse(holder.passa(self.df(rf_ebitda_5a=30.0)).iloc[0])
        self.assertFalse(holder.passa(self.df(rf_ebitda_5a=float("nan"))).iloc[0])
        self.assertFalse(holder.passa(self.df(setor="Intermediários Financeiros")).iloc[0])

    def test_controle(self):
        self.assertEqual(holder.controle("PETR3", None), "estatal")
        for t in ("PETR4", "CMIG4", "SAPR11", "BRSR6"):                 # PN e unit da estatal também
            self.assertEqual(holder.controle(t, None), "estatal")
        perfis = {"BBDC3": {"controle": "corporation"}}
        self.assertEqual(holder.perfil_da_empresa("BBDC4", perfis), {"controle": "corporation"})
        self.assertIsNone(holder.perfil_da_empresa("ITUB4", perfis))
        self.assertIsNone(holder.controle("WEGE3", None))
        self.assertEqual(holder.controle("WEGE3", {"controle": "dono"}), "dono")
        self.assertIsNone(holder.controle("WEGE3", {"controle": "incerto"}))

    def test_alertas_e_quarentena(self):
        r = pd.Series(dict(financeira=False, div_liq_ebitda=5.0, anos_hist=6, fco_ebitda5=40.0, valor_mercado=5e8,
                           controle=None, lucro_12m=-1.0, lucro_ult=10.0, rf_ebitda_5a=30.0, h_selo_ok=2, h_selo_ant=4))
        self.assertEqual(len(holder.alertas(r)), 5)
        self.assertEqual(len(holder.quarentena(r)), 3)
        ok = pd.Series(dict(financeira=False, div_liq_ebitda=1.0, anos_hist=10, fco_ebitda5=90.0, valor_mercado=5e9,
                            controle="dono", lucro_12m=1.0, lucro_ult=1.0, rf_ebitda_5a=5.0, h_selo_ok=5, h_selo_ant=5))
        self.assertEqual(holder.alertas(ok), [])
        self.assertEqual(holder.quarentena(ok), [])


class TestResumoNovo(unittest.TestCase):
    def test_normalizar_antigo_e_novo(self):
        antigo = resumo.normalizar({"o_que_faz": "X", "diferenciais": ["a"], "historia": "longa", "porter": {}})
        self.assertEqual(antigo["controle"], "incerto")
        self.assertNotIn("historia", antigo)                       # campos que saíram do formato são descartados
        self.assertFalse(resumo.completo(antigo))
        novo = resumo.normalizar({
            "o_que_faz": "X", "segmentos": [{"nome": "A", "peso": "principal"}, {"nome": ""}, "lixo"],
            "onde_atua": "BR", "como_atua": "Y", "posicao_mercado": "líder", "concorrentes": ["B", "C"],
            "fosso": "custo", "controle": "dono", "protecao": "alta", "vs_setor": "z", "sintese": "S"})
        self.assertTrue(resumo.completo(novo))
        self.assertEqual(novo["segmentos"], [{"nome": "A", "peso": "principal"}])
        self.assertEqual(novo["concorrentes"], "B; C")
        self.assertEqual(resumo.normalizar(novo), novo)            # idempotente

    def test_resumos_publicados_tem_tamanho_de_visao_geral(self):
        import json
        dados = json.loads((Path(__file__).parent.parent / "resumos.json").read_text(encoding="utf-8"))
        for t, item in dados.items():
            with self.subTest(t):
                self.assertTrue(resumo.completo(item["perfil"]))
                self.assertLess(resumo.palavras(item["perfil"]), resumo.TAMANHO_ALVO * 1.4)

    def test_schema_estrito(self):
        def checar(s):
            if s.get("type") == "object":
                self.assertFalse(s["additionalProperties"])
                self.assertEqual(set(s["required"]), set(s["properties"]))
                for v in s["properties"].values():
                    checar(v)
        checar(resumo.SCHEMA)

    def test_banco_sem_ebitda_no_contexto(self):
        outros = [linha(ticker=f"B{i}3", setor="Intermediários Financeiros") for i in range(4)]
        df = prep(linha(setor="Intermediários Financeiros"), *outros)
        ctx = resumo.contexto_setor(df, df.iloc[0])
        self.assertNotIn("EBITDA", ctx)
        self.assertIn("ROE", ctx)
        self.assertIn("EBITDA", resumo.SISTEMA)  # a regra para bancos está no prompt


class TestResumosJson(unittest.TestCase):
    def test_salvar_e_sincronizar(self):
        import gerar_resumos as g
        orig_db, orig_js = db.DB_PATH, g.RESUMOS_JSON
        with tempfile.TemporaryDirectory() as d:
            db.DB_PATH, g.RESUMOS_JSON = Path(d) / "t.db", Path(d) / "resumos.json"
            try:
                arq = Path(d) / "novos.json"
                arq.write_text(json.dumps({"WEGE3": {"o_que_faz": "Motores", "controle": "dono"}}), encoding="utf-8")
                self.assertEqual(g.salvar(arq), ["WEGE3"])
                self.assertEqual(db.ler_perfil("WEGE3")["controle"], "dono")
                self.assertEqual(g.motivo_pendente(db.ler_perfil("WEGE3")), "formato antigo")
                db.DB_PATH = Path(d) / "outro.db"          # banco novo: resumos.json repõe
                self.assertEqual(g.sincronizar(), 1)
                self.assertEqual(db.ler_perfil("WEGE3")["o_que_faz"], "Motores")
                self.assertEqual(g.motivo_pendente(None), "sem resumo")
            finally:
                db.DB_PATH, g.RESUMOS_JSON = orig_db, orig_js


class TestTierHolder(unittest.TestCase):
    def base(self, **kw):
        d = dict(ticker="AAAA3", tipo="ON NM", financeira=False, controle=None,
                 t_cv_lucro=0.10, t_oscil=5.0, t_minorit=0.0)
        return d | kw

    def tier(self, *linhas):
        return holder.tier_holder(pd.DataFrame(list(linhas)))

    def test_estavel_simples_novo_mercado_e_tier1(self):
        t = self.tier(self.base())
        self.assertEqual(t["h_tier"].iloc[0], 1)
        self.assertEqual(t["h_risco"].iloc[0], 0)

    def test_estatal_soma_penalidade_sem_excluir(self):
        t = self.tier(self.base(), self.base(controle="estatal"))
        self.assertEqual(t["h_risco"].iloc[1] - t["h_risco"].iloc[0], holder.PENALIDADE_ESTATAL)
        self.assertTrue(t["h_tier"].notna().all())

    def test_governanca_e_tag_along(self):
        self.assertEqual(holder.governanca("ITUB4", "PN N1"), (40, False))   # tag along no estatuto
        self.assertEqual(holder.governanca("ISAE4", "PN"), (75, True))
        self.assertEqual(holder.governanca("ALUP11", "UNT N2"), (40, False))
        self.assertEqual(holder.governanca("EGIE3", "ON"), (25, False))
        t = self.tier(self.base(ticker="ISAE4", tipo="PN"))
        self.assertTrue(t["h_sem_tag"].iloc[0])

    def test_lucro_volatil_e_prejuizo_pioram(self):
        t = self.tier(self.base(t_cv_lucro=0.9, t_oscil=40.0), self.base(t_cv_lucro=float("inf"), t_oscil=float("nan")))
        self.assertEqual(list(t["h_tier"]), [4, 4])

    def test_sem_historico_sem_tier(self):
        t = self.tier(self.base(t_cv_lucro=float("nan")))
        self.assertTrue(math.isnan(t["h_tier"].iloc[0]))

    def test_crescimento_constante_nao_e_risco(self):
        anos = list(range(2016, 2026))
        lucro = [100 * 1.2 ** i for i in range(10)]
        h = pd.DataFrame({"ano": anos, "lucro": lucro, "lucro_ctrl": lucro, "ebitda": [x * 2 for x in lucro],
                          "roe": [20.0] * 10})
        m = holder._metricas_tier(h, False)
        self.assertLess(m["t_cv_lucro"], 0.15)              # 20% a.a. constante: oscilação baixa (cv bruto ≈ 0,6)
        self.assertLess(m["t_oscil"], 1)
        t = holder.tier_holder(pd.DataFrame([self.base(**m)]))
        self.assertEqual(t["h_tier"].iloc[0], 1)


if __name__ == "__main__":
    unittest.main()
