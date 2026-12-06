"""Regras de negócio: indicadores derivados, Filtro Sócio, medianas do setor e formatação."""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

SETORES_FINANCEIROS = {"Intermediários Financeiros", "Previdência e Seguros"}
SETORES_UTILITIES = {"Energia Elétrica", "Água e Saneamento", "Gás"}
AVISO_FINANCEIRA = "Analisar à parte"
# Ação ON: 4 caracteres + final 3. Do 2º ao 4º pode haver dígito (B3SA3). Exclui units (11) e BDRs (33, 34…).
PADRAO_ON = r"[A-Z][A-Z0-9]{3}3"


@dataclass(frozen=True)
class Indicador:
    rotulo: str
    grupo: str
    tipo: str             # 'pct' | 'x' | 'brl' | 'preco'
    melhor: str | None    # 'alto' | 'baixo' | None (sem direção clara)
    so_positivo: bool = False  # valores <= 0 não são comparáveis (ex.: P/L de empresa com prejuízo)
    ajuda: str = ""


INDICADORES: dict[str, Indicador] = {
    "pl": Indicador("P/L", "Valuation", "x", "baixo", True,
                    "Preço / Lucro. Anos de lucro atual para pagar o preço da ação."),
    "pvp": Indicador("P/VP", "Valuation", "x", "baixo", True,
                     "Preço / Valor Patrimonial. Quanto o mercado paga sobre o patrimônio."),
    "psr": Indicador("PSR", "Valuation", "x", "baixo", True, "Preço / Receita líquida por ação."),
    "p_ebit": Indicador("P/EBIT", "Valuation", "x", "baixo", True, "Preço / EBIT por ação."),
    "ev_ebitda": Indicador("EV/EBITDA", "Valuation", "x", "baixo", True,
                           "Valor da firma / EBITDA. Considera a dívida da empresa."),
    "dy": Indicador("Div. Yield (%)", "Valuation", "pct", "alto", False,
                    "Dividendos pagos nos últimos 12 meses / preço."),
    "roe": Indicador("ROE (%)", "Rentabilidade", "pct", "alto", False,
                     "Retorno sobre o patrimônio líquido: lucro / PL."),
    "roic": Indicador("ROIC (%)", "Rentabilidade", "pct", "alto", False,
                      "Retorno sobre o capital investido (inclui dívida)."),
    "mrg_bruta": Indicador("Margem bruta (%)", "Margens", "pct", "alto"),
    "mrg_ebit": Indicador("Margem EBIT (%)", "Margens", "pct", "alto",
                          ajuda="Lucro operacional / receita líquida."),
    "mrg_liq": Indicador("Margem líquida (%)", "Margens", "pct", "alto",
                         ajuda="Lucro líquido / receita líquida."),
    "div_liq_ebitda": Indicador("Dív.Líq/EBITDA", "Endividamento", "x", "baixo", False,
                                "Quantos anos de EBITDA para quitar a dívida líquida. Negativo = caixa líquido."),
    "div_bruta_pl": Indicador("Dív.Bruta/PL", "Endividamento", "x", "baixo", False,
                              "Dívida bruta / patrimônio líquido."),
    "div_liq_pl": Indicador("Dív.Líq/PL", "Endividamento", "x", "baixo", False,
                            "Dívida líquida / patrimônio líquido."),
    "liq_corr": Indicador("Liquidez corrente", "Liquidez", "x", "alto", False,
                          "Ativo circulante / passivo circulante. Acima de 1 é folgado."),
    "liq_2m": Indicador("Liquidez 2 meses (R$/dia)", "Liquidez", "brl", "alto", False,
                        "Volume médio diário negociado nos últimos 2 meses."),
    "cresc_rec_5a": Indicador("Cresc. receita 5a (%)", "Crescimento", "pct", "alto", False,
                              "Crescimento anual composto da receita nos últimos 5 anos."),
}

# Indicadores baseados em dívida/EBITDA: não valem para bancos/seguradoras (dívida é matéria-prima deles).
NAO_SE_APLICAM_A_FINANCEIRAS = {"div_liq_ebitda", "div_bruta_pl", "div_liq_pl", "ev_ebitda"}


# ------------------------------------------------------------------ derivados
def preparar(df: pd.DataFrame) -> pd.DataFrame:
    """Adiciona colunas derivadas e marca bancos/seguradoras."""
    if df.empty:
        return df
    df = df.copy()
    df["setor"] = df["setor"].replace("", np.nan)  # o site traz setor vazio para alguns papéis
    df["financeira"] = df["setor"].isin(SETORES_FINANCEIROS)
    df["utility"] = df["setor"].isin(SETORES_UTILITIES)
    df["aviso"] = np.where(df["financeira"], AVISO_FINANCEIRA, "")

    # EBITDA 12m sem depender do preço: EV = EBIT × (EV/EBIT)  e  EBITDA = EV / (EV/EBITDA)
    ev = df["ebit_12m"] * df["ev_ebit"]
    valido = (ev > 0) & (df["ev_ebitda"] > 0)
    df["ebitda_12m"] = np.where(valido, ev / df["ev_ebitda"], np.nan)
    df["div_liq_ebitda"] = df["div_liquida"] / df["ebitda_12m"]
    df["div_bruta_pl"] = np.where(df["patrimonio"] > 0, df["div_bruta"] / df["patrimonio"], np.nan)

    # Bancos/seguradoras: indicadores de dívida/operacionais não fazem sentido.
    for k in NAO_SE_APLICAM_A_FINANCEIRAS:
        if k in df:
            df.loc[df["financeira"], k] = np.nan
    return df


# ------------------------------------------------------------------ Filtro Sócio
# Negócios com receita protegida (concessão, tarifa regulada, contratos longos) aguentam um pouco mais de dívida.
SUBSETORES_PROTEGIDOS = {"Exploração de Rodovias", "Transporte Ferroviário"}
LIMITE_POR_PROTECAO = {"alta": "div_max_alta", "média": "div_max_protegida"}


@dataclass
class ParametrosSocio:
    """Filtro Sócio 2.0: olha 5 anos de balanço (CVM) além dos últimos 12 meses."""
    liq_min: float = 1_000_000.0
    roic_min: float = 12.0            # ROIC típico (mediana) dos últimos 5 anos
    roic_min_hoje: float = 10.0       # ROIC dos últimos 12 meses
    reducao_utilities: float = 4.0    # energia, saneamento e gás: retorno menor, mas estável
    roe_min_fin: float = 15.0         # bancos e seguradoras: ROE típico de 5 anos (ROIC não se aplica)
    roe_min_fin_hoje: float = 12.0
    div_max: float = 3.0              # Dív.Líq/EBITDA: hoje e em 4 dos últimos 5 anos
    div_max_protegida: float = 4.0    # utilities, concessões e resumo de IA com proteção "média"
    div_max_alta: float = 5.0         # resumo de IA com proteção "alta" (contratos longos, fosso muito grande)
    consistencia_min: int = 0         # 0 = não exige; N = exige selo de consistência >= N


def limite_divida(df: pd.DataFrame, p: ParametrosSocio = ParametrosSocio()) -> pd.Series:
    """Dív.Líq/EBITDA máximo de cada ação, conforme a proteção da receita."""
    protegida = df["utility"] | df.get("subsetor", pd.Series("", index=df.index)).isin(SUBSETORES_PROTEGIDOS)
    lim = pd.Series(np.where(protegida, p.div_max_protegida, p.div_max), index=df.index, dtype=float)
    if "protecao" in df:
        for nivel, campo in LIMITE_POR_PROTECAO.items():
            lim = lim.where(df["protecao"] != nivel, np.maximum(lim, getattr(p, campo)))
    return lim


def criterios_socio(df: pd.DataFrame, p: ParametrosSocio = ParametrosSocio()) -> pd.DataFrame:
    """Um booleano por critério (NaN conta como reprovado). Precisa do histórico CVM (consistencia.anexar)."""
    col = lambda c: df[c] if c in df else pd.Series(np.nan, index=df.index)  # noqa: E731
    fin = df["financeira"].astype(bool)
    reducao = np.where(df["utility"], p.reducao_utilities, 0.0)
    roic_hoje = df["roic"].fillna(col("roic_ult"))
    retorno = np.where(
        fin,
        (col("roe_med5") >= p.roe_min_fin) & (df["roe"] >= p.roe_min_fin_hoje),
        (col("roic_med5") >= p.roic_min - reducao) & (roic_hoje >= p.roic_min_hoje - reducao))
    lim = limite_divida(df, p)
    anos = pd.concat([col(f"dle_a{i}") for i in range(1, 6)], axis=1)
    anos_ok = anos.lt(lim, axis=0).sum(axis=1)
    anos_conhecidos = anos.notna().sum(axis=1)
    out = pd.DataFrame({
        "ON (final 3)": df["ticker"].str.fullmatch(PADRAO_ON),
        "Liquidez": df["liq_2m"] >= p.liq_min,
        "Lucro 5 anos": (col("lucro_anos5") >= 5) & (df["lucro_12m"] > 0),
        "Retorno 5 anos": pd.Series(retorno, index=df.index).astype(bool),
        "Dívida 5 anos": fin | ((df["div_liq_ebitda"] < lim) & (anos_conhecidos >= 4) & (anos_ok >= 4)),
    }, index=df.index)
    if p.consistencia_min:  # critério opcional: história comprovada (ver consistencia.py)
        out[f"Consistência ≥ {p.consistencia_min}"] = col("selo_ok") >= p.consistencia_min
    return out.fillna(False).astype(bool)


def passa_filtro_socio(df: pd.DataFrame, p: ParametrosSocio = ParametrosSocio()) -> pd.Series:
    return criterios_socio(df, p).all(axis=1)


# ------------------------------------------------------------------ setor
# Nota de qualidade dentro do setor. Cada indicador vira "% das empresas do setor que esta supera" e entra com o
# peso abaixo; a participação no setor entra pelo valor (fatia do lucro do setor comparada à da líder).
# Empresas com menos de PARTICIPACAO_MIN do setor ficam fora: crescer rápido sobre base pequena é outro momento.
# (chave, coluna, maior é melhor?, peso)
COMPONENTES_QUALIDADE = [
    ("Retorno", "roic_med5", True, 30),       # ROIC típico de 5 anos (bancos/seguradoras: ROE típico)
    ("Crescimento", "cagr_rec5", True, 5),    # receita, 5 anos (bancos/seguradoras: não entra, segue a Selic)
    ("Crescimento", "cagr_lucro", True, 10),  # lucro, até 10 anos
    ("Dívida", "_div_rel", False, 15),        # Dív.Líq/EBITDA ÷ limite da empresa (3, 4 ou 5); bancos: não entra
    ("Consistência", "selo_ok", True, 15),    # selo ◆ de 0 a 5
    ("Margem", "mrg_ebit", True, 5),
]
PESO_PARTICIPACAO = 30   # fatia do lucro do setor: raiz(fatia / fatia da líder) × 100
CRESC_MAX = 15.0         # crescimento acima de 15% a.a. conta como 15% (evita o efeito "base pequena")
PARTICIPACAO_MIN = 1.0   # % do lucro (ou da receita/patrimônio) do setor para entrar no ranking
FORA_DO_RANKING = ("ITSA",)  # holdings que repetiriam a empresa controlada no mesmo setor (Itaúsa = Itaú)
PESO_MINIMO = 60   # só recebe nota quem tem dados para pelo menos 60% do peso, incluindo o retorno
LIQ_MIN_RANKING = 100_000.0


def qualidade_no_setor(df: pd.DataFrame) -> pd.DataFrame:
    """Nota de 0 a 100, posição e participação (%) de cada empresa no seu setor. Precisa do histórico
    (consistencia/holder.anexar). Tickers da mesma empresa (ON, PN, unit) recebem a mesma nota e posição.
    Ficam fora: sem liquidez, com menos de PARTICIPACAO_MIN do setor e as holdings de FORA_DO_RANKING."""
    col = lambda c: df[c] if c in df else pd.Series(np.nan, index=df.index)  # noqa: E731
    d = pd.DataFrame(index=df.index)
    d["setor"] = df["setor"]
    fin = df["financeira"].astype(bool)
    d["roic_med5"] = col("roic_med5").where(~fin, col("roe_med5"))
    d["cagr_rec5"] = col("cagr_rec5").where(~fin).clip(upper=CRESC_MAX)
    d["cagr_lucro"] = col("cagr_lucro").clip(upper=CRESC_MAX)
    d["selo_ok"], d["mrg_ebit"] = col("selo_ok"), col("mrg_ebit")
    d["_div_rel"] = (col("div_liq_ebitda").clip(lower=0) / limite_divida(df)).where(~fin)
    d["_tamanho"] = col("receita_12m").where(~fin, col("patrimonio"))
    d["_lucro"] = col("lucro_12m").clip(lower=0)
    # mesma empresa = mesmo setor e mesmo tamanho; usa o ticker mais líquido como representante
    d["_emp"] = d["setor"].astype(str) + "|" + d["_tamanho"].astype(str)
    d["_liq"] = df["liq_2m"]
    fora = df["ticker"].str[:4].isin(FORA_DO_RANKING)
    base = d[d["setor"].notna() & (d["_liq"] >= LIQ_MIN_RANKING) & d["_tamanho"].notna() & ~fora]
    base = base.sort_values("_liq", ascending=False).drop_duplicates("_emp")
    fatia = lambda c: base[c] / base.groupby("setor")[c].transform("sum") * 100  # noqa: E731
    base = base.assign(part=fatia("_lucro"))
    base = base[(base["part"] >= PARTICIPACAO_MIN) | (fatia("_tamanho") >= PARTICIPACAO_MIN)]
    base = base.assign(part=fatia("_lucro"))   # fatia recalculada só entre as que ficaram
    soma = pd.Series(0.0, index=base.index)
    pesos = pd.Series(0.0, index=base.index)
    for _, c, alto, peso in COMPONENTES_QUALIDADE:
        v = pd.to_numeric(base[c], errors="coerce").replace([np.inf, -np.inf], np.nan)
        pct = v.groupby(base["setor"]).rank(pct=True, ascending=alto) * 100
        ok = pct.notna()
        soma[ok] += pct[ok] * peso
        pesos[ok] += peso
    lider = base["part"] / base.groupby("setor")["part"].transform("max")
    ok = lider.notna()
    soma[ok] += np.sqrt(lider[ok]) * 100 * PESO_PARTICIPACAO
    pesos[ok] += PESO_PARTICIPACAO
    nota = (soma / pesos).where((pesos >= PESO_MINIMO) & base["roic_med5"].notna())
    base = base.assign(nota=nota.round(0))
    base["pos"] = base.groupby("setor")["nota"].rank(ascending=False, method="min")
    base["n"] = base.groupby("setor")["nota"].transform("count")
    tab = base.set_index("_emp")[["nota", "pos", "n", "part"]]
    out = pd.DataFrame({k: d["_emp"].map(tab[k]) for k in ("nota", "pos", "n", "part")}, index=df.index)
    out = out.where((d["_liq"] >= LIQ_MIN_RANKING) & ~fora)
    out.loc[out["nota"].isna(), "part"] = np.nan
    return out.rename(columns={"nota": "nota_setor", "pos": "pos_setor", "n": "n_setor", "part": "part_setor"})


def anexar_qualidade(df: pd.DataFrame) -> pd.DataFrame:
    return df.join(qualidade_no_setor(df)) if not df.empty else df.assign(nota_setor=np.nan, pos_setor=np.nan,
                                                                          n_setor=np.nan, part_setor=np.nan)


def _validos(serie: pd.Series, chave: str) -> pd.Series:
    s = pd.to_numeric(serie, errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()
    if INDICADORES[chave].so_positivo:
        s = s[s > 0]
    return s


def grupo_setor(df: pd.DataFrame, setor: str, liq_min: float = 100_000.0) -> pd.DataFrame:
    return df[(df["setor"] == setor) & (df["liq_2m"] >= liq_min)]


def mediana_setor(df: pd.DataFrame, setor: str, chave: str) -> float:
    g = _validos(grupo_setor(df, setor)[chave], chave)
    return float(g.median()) if len(g) >= 3 else math.nan  # amostra pequena demais não é referência


def percentil_no_setor(df: pd.DataFrame, setor: str, chave: str, valor: float) -> float:
    """% das empresas do setor que esta empresa supera (considerando o que é 'melhor')."""
    ind = INDICADORES[chave]
    g = _validos(grupo_setor(df, setor)[chave], chave)
    if len(g) < 3 or valor is None or pd.isna(valor) or (ind.so_positivo and valor <= 0) or ind.melhor is None:
        return math.nan
    superados = (g < valor) if ind.melhor == "alto" else (g > valor)
    return float(superados.mean() * 100)


# ------------------------------------------------------------------ formatação (pt-BR)
def _br(v: float, casas: int) -> str:
    return f"{v:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def fmt(v, tipo: str) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)) or pd.isna(v):
        return "—"
    if tipo == "pct":
        return f"{_br(v, 1)}%"
    if tipo == "x":
        return _br(v, 2)
    if tipo == "preco":
        return f"R$ {_br(v, 2)}"
    if tipo == "brl":
        return fmt_brl_abrev(v)
    return str(v)


def fmt_brl_abrev(v) -> str:
    if v is None or pd.isna(v):
        return "—"
    a = abs(v)
    for lim, suf in ((1e12, "tri"), (1e9, "bi"), (1e6, "mi"), (1e3, "mil")):
        if a >= lim:
            return f"R$ {_br(v / lim, 1)} {suf}"
    return f"R$ {_br(v, 0)}"
