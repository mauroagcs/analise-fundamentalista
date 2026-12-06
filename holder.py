"""Filtro Holder: análise de sócio inspirada no método do Canal do Holder (Fábio Holder).

Ideia central: 80% da análise está na DRE. Interessa uma empresa que cresce a receita e o EBITDA acima da
inflação, não deixa os juros comerem o resultado e transforma EBITDA em caixa. Valuation é ignorado.

  Eliminatórios (Filtro Holder): ação ON; não estatal; juros (resultado financeiro / EBITDA) ≤ 25% somando os
  5 últimos anos (um ano isolado distorce). Bancos e seguradoras ficam de fora ("analisar à parte").
  Alertas (não eliminam): Dív.Líq/EBITDA > 4; histórico < 8 anos; caixa operacional bem abaixo do EBITDA;
  valor de mercado < R$ 1 bi.
  Selo Holder (0–5): cinco testes de história nos últimos 5 anos (ver CRITERIOS).
  Tipo de empresa: pelo payout mediano (faixas do Holder) e pelo CAPEX / caixa operacional.

As faixas são as citadas pelo Holder nos vídeos; a inflação de referência e o corte do caixa vs EBITDA são
escolhas nossas (ajuste as constantes).
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

import cvm
import db
import regras

PADRAO_ON = re.compile(regras.PADRAO_ON)

RF_EBITDA_MAX = 25.0       # juros acima disso: eliminatório (10% é o ideal)
RF_EBITDA_IDEAL = 10.0
DL_EBITDA_ALERTA = 4.0     # dívida "controlada" até 4x EBITDA
MIN_ANOS = 8               # histórico menor = posição pequena
FCO_EBITDA_MIN = 60.0      # caixa operacional de 5 anos < 60% do EBITDA de 5 anos = alerta
VM_MIN = 1e9               # abaixo de R$ 1 bi a liquidez passa a importar
INFLACAO = 5.5             # IPCA médio de referência (% a.a.) para "crescer acima da inflação"
JANELA = 5
EXIGE = 4

# Estatais conhecidas: usado só quando o resumo de IA ainda não informa o tipo de controle.
ESTATAIS_CONHECIDAS = {"PETR3", "BBAS3", "BBSE3", "CXSE3", "CMIG3", "CSMG3", "SAPR3", "BRSR3",
                       "BAZA3", "BNBR3", "CLSC3", "CASN3", "CEBR3", "BSLI3", "BGIP3", "TELB3", "GPAR3",
                       "BEES3"}

CRITERIOS = [
    ("Receita acima da inflação", f"Receita crescendo mais que {INFLACAO:g}% ao ano (IPCA de referência) nos últimos {JANELA} anos."),
    ("Juros sob controle", f"Resultado financeiro / EBITDA ≤ {RF_EBITDA_MAX:g}% em pelo menos {EXIGE} dos últimos {JANELA} anos."),
    ("EBITDA acima da inflação", f"EBITDA crescendo mais que {INFLACAO:g}% ao ano nos últimos {JANELA} anos."),
    ("Dívida até 4x EBITDA", f"Dív.Líq/EBITDA ≤ {DL_EBITDA_ALERTA:g} (ou caixa líquido) em pelo menos {EXIGE} dos últimos {JANELA} anos."),
    ("Caixa operacional positivo", f"Caixa gerado pelas operações positivo em pelo menos {EXIGE} dos últimos {JANELA} anos."),
]

TIPOS = {
    "dividendos": "Dividendos (payout > 75%)",
    "moderado": "Crescimento moderado/lento (payout 50–75%)",
    "rapido": "Crescimento rápido (payout 25–50%)",
    "acelerado": "Crescimento acelerado (payout < 25%)",
    "turnaround": "Turnaround (prejuízo ou lucro em queda)",
}

# ------------------------------------------------------------------ Tier Holder (estimado)
# A tier list do Holder é qualitativa (risco de carregar por muitos anos). Aqui vira fórmula, calibrada na lista
# dele de elétricas: risco = 40% previsibilidade (oscilação do lucro em torno da tendência, 10 anos) + 35% complexidade + 25% governança, + penalidade se estatal.
TIER_PESOS = {"prev": 0.40, "compl": 0.35, "gov": 0.25}
TIER_CORTES = (20, 35, 55)          # risco até 20 → Tier 1; até 35 → 2; até 55 → 3; acima → 4
PENALIDADE_ESTATAL = 15             # pontos a mais de risco (≈ 1 tier), sem excluir
TIER_ANOS_MIN = 6                   # histórico menor: sem tier
TIER_JANELA = 10
# PN com tag along no estatuto (lista manual: as fontes não trazem esse dado). PN/unit do Nível 2 já têm por regra.
TAG_ALONG_PN = {"ITUB4": 80, "BBDC4": 80}

CONTROLES = {"estatal": "🏛️ Estatal", "dono": "👤 Empresa com dono", "corporation": "🏢 Corporation"}


def eh_on(ticker) -> bool:
    return isinstance(ticker, str) and PADRAO_ON.fullmatch(ticker) is not None


def controle(ticker: str, perfil: dict | None) -> str | None:
    """'estatal' | 'dono' | 'corporation' | None (desconhecido). O resumo de IA tem prioridade."""
    c = (perfil or {}).get("controle")
    if c in CONTROLES:
        return c
    return "estatal" if ticker[:4] in {t[:4] for t in ESTATAIS_CONHECIDAS} else None   # vale para ON, PN e unit


def perfil_da_empresa(ticker: str, perfis: dict) -> dict | None:
    """Resumo do próprio ticker ou, se não houver, de outra classe da mesma empresa (BBDC3 serve para BBDC4)."""
    if ticker in perfis:
        return perfis[ticker]
    return next((p for t, p in sorted(perfis.items()) if t[:4] == ticker[:4]), None)


def _cagr_janela(serie: pd.Series) -> float:
    """Crescimento anual composto entre o 1º e o último ano da janela (NaN se algum extremo ≤ 0)."""
    s = pd.to_numeric(serie, errors="coerce").dropna()
    if len(s) < 3 or s.iloc[0] <= 0 or s.iloc[-1] <= 0:
        return np.nan
    return ((s.iloc[-1] / s.iloc[0]) ** (1 / (len(s) - 1)) - 1) * 100


def _testes(h: pd.DataFrame) -> list[tuple[str, bool | None, str]]:
    ult = h.tail(JANELA)
    out = []
    cr = _cagr_janela(ult["receita"])
    out.append((CRITERIOS[0][0], None if np.isnan(cr) else bool(cr > INFLACAO),
                "sem dados" if np.isnan(cr) else f"receita {cr:+.1f}% ao ano".replace(".", ",")))
    rf = ult["rf_ebitda"].dropna()
    if len(rf) >= EXIGE:
        k = int((rf <= RF_EBITDA_MAX).sum())
        out.append((CRITERIOS[1][0], k >= EXIGE, f"juros ≤ {RF_EBITDA_MAX:g}% do EBITDA em {k} de {len(rf)} anos"))
    else:
        out.append((CRITERIOS[1][0], None, "sem dados"))
    ce = _cagr_janela(ult["ebitda"])
    out.append((CRITERIOS[2][0], None if np.isnan(ce) else bool(ce > INFLACAO),
                "sem dados ou EBITDA negativo" if np.isnan(ce) else f"EBITDA {ce:+.1f}% ao ano".replace(".", ",")))
    conhecido = ult["divida_liquida"].notna()
    bom = conhecido & ((ult["divida_liquida"] < 0) | (ult["div_liq_ebitda"] <= DL_EBITDA_ALERTA))
    if conhecido.sum() >= EXIGE:
        out.append((CRITERIOS[3][0], int(bom.sum()) >= EXIGE, f"dívida ok em {int(bom.sum())} de {int(conhecido.sum())} anos"))
    else:
        out.append((CRITERIOS[3][0], None, "sem dados"))
    fco = ult["fco"].dropna()
    if len(fco) >= EXIGE:
        k = int((fco > 0).sum())
        out.append((CRITERIOS[4][0], k >= EXIGE, f"positivo em {k} de {len(fco)} anos"))
    else:
        out.append((CRITERIOS[4][0], None, "sem dados"))
    return out


def _mediana(s: pd.Series) -> float:
    s = pd.to_numeric(s, errors="coerce").dropna()
    return float(s.median()) if len(s) else np.nan


def juros_5a(ult: pd.DataFrame) -> float:
    """Despesa financeira líquida somada nos últimos anos / EBITDA somado (%). Somar evita que um ano com EBITDA
    pequeno ou um ano atípico distorça a média. Precisa de pelo menos 3 anos com os dois dados."""
    rf = -pd.to_numeric(ult["resultado_fin"], errors="coerce")
    eb = pd.to_numeric(ult["ebitda"], errors="coerce")
    ok = rf.notna() & eb.notna()
    if ok.sum() < 3 or eb[ok].sum() <= 0:
        return np.nan
    return float(rf[ok].sum() / eb[ok].sum() * 100)


def tipo_empresa(h: pd.DataFrame) -> tuple[str | None, str]:
    """(chave de TIPOS, frase sobre o CAPEX). Turnaround: prejuízo no último ano, em 2 dos 3 últimos, ou lucro
    dos 3 últimos anos menos da metade do dos 3 anteriores."""
    lucro = h["lucro_ctrl"].fillna(h["lucro"]).dropna()
    ult = h.tail(JANELA)
    capex = _mediana(ult["capex_fco"])
    if np.isnan(capex):
        frase = ""
    elif capex > 100:
        frase = "investe mais do que gera de caixa (acelerador no máximo, com dívida)"
    elif capex >= 100 / 3:
        frase = "investe ⅓ ou mais do caixa operacional em crescimento"
    elif capex <= 10:
        frase = "investe pouco (perto de só repor a depreciação): empresa madura"
    else:
        frase = "investe uma parte moderada do caixa operacional"
    if len(lucro) >= 3:
        u3 = lucro.tail(3)
        a3 = lucro.iloc[-6:-3] if len(lucro) >= 6 else pd.Series(dtype=float)
        if u3.iloc[-1] <= 0 or (u3 <= 0).sum() >= 2 or (len(a3) == 3 and a3.median() > 0 and u3.median() < a3.median() / 2):
            return "turnaround", frase
    po = _mediana(ult["payout"])
    if np.isnan(po):
        return None, frase
    if po > 75:
        return "dividendos", frase
    if po >= 50:
        return "moderado", frase
    if po >= 25:
        return "rapido", frase
    return "acelerado", frase


def _metricas_tier(h: pd.DataFrame, financeira: bool) -> dict:
    """Previsibilidade e complexidade nos últimos TIER_JANELA anos (entradas do Tier Holder)."""
    j = h.tail(TIER_JANELA)
    lucro = pd.to_numeric(j["lucro_ctrl"].fillna(j["lucro"]), errors="coerce")
    if len(j) < TIER_ANOS_MIN or lucro.isna().all():
        return {"t_cv_lucro": np.nan, "t_oscil": np.nan, "t_minorit": np.nan}
    # oscilação do lucro em torno da sua tendência (crescer de forma constante não é imprevisível)
    ok = lucro.notna().to_numpy()
    y = lucro.to_numpy(dtype=float)[ok]
    x = np.arange(len(lucro))[ok]
    res = y - np.polyval(np.polyfit(x, y, 1), x) if len(y) >= TIER_ANOS_MIN else np.array([np.nan])
    cv = float(res.std(ddof=1) / y.mean()) if len(y) >= TIER_ANOS_MIN and y.mean() > 0 else np.inf
    if financeira:   # banco não tem EBITDA e a receita segue a Selic: oscilação do ROE (pontos percentuais)
        oscil = float(pd.to_numeric(j["roe"], errors="coerce").std())
    else:            # lucro que se descola do EBITDA = itens não recorrentes, participações, ajustes
        eb = pd.to_numeric(j["ebitda"], errors="coerce")
        oscil = float((lucro / eb.where(eb > 0)).std() * 100)
    tot = pd.to_numeric(j["lucro"], errors="coerce")
    mino = ((tot - pd.to_numeric(j["lucro_ctrl"], errors="coerce")).abs() / tot.abs()).tail(JANELA).median()
    return {"t_cv_lucro": cv, "t_oscil": oscil, "t_minorit": float(mino * 100) if pd.notna(mino) else 0.0}


def governanca(ticker: str, tipo: str) -> tuple[int, bool]:
    """(pontos de risco 0–75, sem tag along?). ON Novo Mercado 0 · outras ON 25 · PN/unit com tag along 40 ·
    unit sem tag along conhecido 50 · PN sem tag along 75."""
    tipo = tipo if isinstance(tipo, str) else ""
    if "NM" in tipo:
        return 0, False
    if eh_on(ticker) or tipo.startswith("ON"):
        return 25, False
    if "N2" in tipo or ticker in TAG_ALONG_PN:
        return 40, False
    return (50, False) if tipo.startswith("UNT") else (75, True)


def tier_holder(df: pd.DataFrame) -> pd.DataFrame:
    """h_risco (0–100+), h_tier (1–4) e h_sem_tag para cada ação. Precisa de anexar() (métricas t_*)."""
    cl = lambda x: np.clip(x, 0, 1) * 100  # noqa: E731
    fin = df["financeira"].astype(bool)
    cv = pd.to_numeric(df["t_cv_lucro"], errors="coerce").replace(np.inf, 99)
    prev = cl((cv - 0.1) / 0.6)
    osc = pd.to_numeric(df["t_oscil"], errors="coerce")
    compl = 0.7 * cl(np.where(fin, (osc - 2) / 8, (osc - 5) / 30)) \
        + 0.3 * cl(pd.to_numeric(df["t_minorit"], errors="coerce").fillna(0) / 50)
    compl = compl.where(osc.notna(), 70.0)   # lucro sem base comparável (EBITDA ≤ 0): conta como complexo
    gov = [governanca(t, tp) for t, tp in zip(df["ticker"], df["tipo"])]
    gov_pts = pd.Series([g[0] for g in gov], index=df.index, dtype=float)
    est = pd.Series(np.where(df["controle"] == "estatal", PENALIDADE_ESTATAL, 0.0), index=df.index)
    risco = (TIER_PESOS["prev"] * prev + TIER_PESOS["compl"] * compl + TIER_PESOS["gov"] * gov_pts + est)
    risco = risco.where(cv.notna())
    tier = pd.cut(risco, [-np.inf, *TIER_CORTES, np.inf], labels=[1, 2, 3, 4]).astype(float)
    return pd.DataFrame({"h_risco": risco.round(0), "h_tier": tier, "h_sem_tag": [g[1] for g in gov],
                         "h_prev": prev.where(cv.notna()).round(0), "h_compl": compl.where(cv.notna()).round(0),
                         "h_gov": gov_pts.where(cv.notna()), "h_est": est.where(cv.notna())}, index=df.index)


def texto_tier(r) -> str | None:
    """'Tier Holder 2 (risco 28)' para uma linha já anexada; None se não há tier."""
    if pd.isna(r.get("h_tier")):
        return None
    return f"Tier Holder {int(r['h_tier'])} (risco {int(r['h_risco'])})" + (" · ⚠️ PN sem tag along conhecido"
                                                                            if r.get("h_sem_tag") else "")


def partes_tier(r) -> list[tuple[str, float, str]]:
    """(componente, pontos de risco que somou, explicação) para mostrar como o tier foi calculado."""
    if pd.isna(r.get("h_tier")):
        return []
    return [
        ("Previsibilidade", TIER_PESOS["prev"] * r["h_prev"], "quanto o lucro oscila em torno da tendência em 10 anos"),
        ("Complexidade", TIER_PESOS["compl"] * r["h_compl"], "lucro que se descola do EBITDA (bancos: ROE que oscila) "
                                                            "e peso dos minoritários"),
        ("Governança", TIER_PESOS["gov"] * r["h_gov"], "ON Novo Mercado melhor; PN sem tag along pior"),
        ("Estatal", r["h_est"], f"+{PENALIDADE_ESTATAL} pontos se o governo controla (não exclui)"),
    ]


def avaliar(h: pd.DataFrame, financeira: bool) -> dict:
    """h = cvm.indicadores_anuais(histórico de uma empresa)."""
    n = len(h)
    ult = h.tail(JANELA)
    testes = [(nome, None, "banco/seguradora: analisar à parte") for nome, _ in CRITERIOS] if financeira else _testes(h)
    # selo do ano anterior: para detectar piora (regra de "quarentena")
    ant = _testes(h.iloc[:-1]) if (not financeira and n > JANELA) else []
    eb5, fc5 = pd.to_numeric(ult["ebitda"], errors="coerce").sum(min_count=3), pd.to_numeric(ult["fco"], errors="coerce").sum(min_count=3)
    tipo, capex_frase = tipo_empresa(h) if n else (None, "")
    lucro = h["lucro_ctrl"].fillna(h["lucro"])
    return {
        **_metricas_tier(h, financeira),
        "testes": testes,
        "selo_ok": sum(1 for t in testes if t[1]),
        "selo_n": sum(1 for t in testes if t[1] is not None),
        "selo_ant": sum(1 for t in ant if t[1]) if ant else np.nan,
        "rf_ebitda_5a": juros_5a(ult),
        "cagr_rec5": _cagr_janela(ult["receita"]),
        "cagr_ebitda5": _cagr_janela(ult["ebitda"]),
        "fco_ebitda5": float(fc5 / eb5 * 100) if pd.notna(eb5) and eb5 > 0 and pd.notna(fc5) else np.nan,
        "payout5": _mediana(ult["payout"]),
        "capex_fco5": _mediana(ult["capex_fco"]),
        "capex_frase": capex_frase,
        "tipo": tipo,
        "lucro_ult": float(lucro.iloc[-1]) if n and pd.notna(lucro.iloc[-1]) else np.nan,
        "anos": n,
    }


CAMPOS = ["h_selo_ok", "h_selo_n", "h_selo_ant", "rf_ebitda_5a", "cagr_rec5", "cagr_ebitda5",
          "fco_ebitda5", "payout5", "capex_fco5", "tipo_emp", "lucro_ult", "controle", "protecao",
          "t_cv_lucro", "t_oscil", "t_minorit", "h_risco", "h_tier", "h_sem_tag", "h_prev", "h_compl",
          "h_gov", "h_est"]


def anexar(df: pd.DataFrame) -> pd.DataFrame:
    """Acrescenta as métricas do Holder e o tipo de controle ao DataFrame de ações."""
    df = df.copy()
    for c in CAMPOS:
        df[c] = np.nan
    df["tipo_emp"] = df["tipo_emp"].astype(object)
    perfis = db.ler_perfis()
    df["controle"] = [controle(t, perfil_da_empresa(t, perfis)) for t in df["ticker"]]
    # proteção da receita (resumo de IA): sobe o limite de dívida do Filtro Sócio
    df["protecao"] = [(perfil_da_empresa(t, perfis) or {}).get("protecao") for t in df["ticker"]]
    if df.empty or db.meta_get("historico_em") is None:
        return df
    todo, mapa = db.ler_todo_historico(), db.mapa_tickers()
    if todo.empty or not mapa:
        return df
    fin_por_cd = {mapa[t]: bool(f) for t, f in zip(df["ticker"], df["financeira"]) if t in mapa}
    linhas = {}
    for cd, g in todo.groupby("cd_cvm"):
        if cd in fin_por_cd:
            r = avaliar(cvm.indicadores_anuais(g), fin_por_cd[cd])
            linhas[cd] = {"h_selo_ok": r["selo_ok"], "h_selo_n": r["selo_n"], "h_selo_ant": r["selo_ant"],
                          "tipo_emp": r["tipo"]} | {k: r[k] for k in ("rf_ebitda_5a", "cagr_rec5",
                                                                      "cagr_ebitda5", "fco_ebitda5", "payout5",
                                                                      "capex_fco5", "lucro_ult",
                                                                      "t_cv_lucro", "t_oscil", "t_minorit")}
    if not linhas:
        return df
    tab = pd.DataFrame.from_dict(linhas, orient="index")
    cds = df["ticker"].map(mapa)
    for c in tab.columns:
        df[c] = cds.map(tab[c])
    t = tier_holder(df)
    for c in t.columns:
        df[c] = t[c]
    return df


# ------------------------------------------------------------------ filtro, alertas e quarentena
def criterios(df: pd.DataFrame) -> pd.DataFrame:
    """Eliminatórios do Filtro Holder (NaN conta como reprovado)."""
    out = pd.DataFrame({
        "ON (final 3)": df["ticker"].map(eh_on),
        "Não estatal": df["controle"] != "estatal",
        "Fora de bancos/seguros": ~df["financeira"].astype(bool),
        f"Juros ≤ {RF_EBITDA_MAX:g}% do EBITDA": df["rf_ebitda_5a"] <= RF_EBITDA_MAX,
    }, index=df.index)
    return out.fillna(False).astype(bool)


def passa(df: pd.DataFrame) -> pd.Series:
    return criterios(df).all(axis=1)


def alertas(r) -> list[str]:
    """Alertas que não eliminam, para uma linha do DataFrame já anexado."""
    a = []
    if not r.get("financeira") and pd.notna(r.get("div_liq_ebitda")) and r["div_liq_ebitda"] > DL_EBITDA_ALERTA:
        a.append(f"Dív.Líq/EBITDA acima de {DL_EBITDA_ALERTA:g}x")
    anos = r.get("anos_hist")
    if pd.notna(anos) and anos < MIN_ANOS:
        a.append(f"Só {int(anos)} anos de histórico: se entrar, posição pequena")
    if pd.notna(r.get("fco_ebitda5")) and r["fco_ebitda5"] < FCO_EBITDA_MIN:
        a.append(f"Caixa operacional de 5 anos é só {r['fco_ebitda5']:.0f}% do EBITDA".replace(".", ","))
    if pd.notna(r.get("valor_mercado")) and r["valor_mercado"] < VM_MIN:
        a.append("Valor de mercado < R$ 1 bi: atenção à liquidez")
    if pd.isna(r.get("controle")):
        a.append("Tipo de controle ainda não identificado (gere o resumo de IA)")
    return a


def quarentena(r) -> list[str]:
    """Motivos para parar de comprar (regra de venda do Holder). Lista vazia = sem quarentena."""
    m = []
    if (pd.notna(r.get("lucro_12m")) and r["lucro_12m"] < 0) or (pd.notna(r.get("lucro_ult")) and r["lucro_ult"] < 0):
        m.append("prejuízo")
    if not r.get("financeira") and pd.notna(r.get("rf_ebitda_5a")) and r["rf_ebitda_5a"] > RF_EBITDA_MAX:
        m.append(f"juros acima de {RF_EBITDA_MAX:g}% do EBITDA nos últimos 5 anos")
    if pd.notna(r.get("h_selo_ant")) and pd.notna(r.get("h_selo_ok")) and r["h_selo_ok"] < r["h_selo_ant"]:
        m.append(f"selo Holder caiu de {int(r['h_selo_ant'])} para {int(r['h_selo_ok'])}")
    return m
