"""Resumo da empresa: pontos fortes/fracos pelos números (local) e perfil do negócio via Claude (opcional)."""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

import consistencia
import regras
from regras import fmt

MODELO_IA = "claude-opus-5-5"
MAX_PONTOS = 8


# ------------------------------------------------------------------ pontos pelos números
def _med(df: pd.DataFrame, r: pd.Series, chave: str) -> float:
    return regras.mediana_setor(df, r["setor"], chave) if isinstance(r["setor"], str) else np.nan


def _vs_setor(df, r, chave: str) -> str:
    m = _med(df, r, chave)
    return "" if pd.isna(m) else f" (mediana do setor: {fmt(m, regras.INDICADORES[chave].tipo)})"


def pontos_dados(df: pd.DataFrame, r: pd.Series, h: pd.DataFrame | None = None) -> tuple[list[str], list[str]]:
    """Pontos fortes e fracos deduzidos dos indicadores (e do histórico, se houver). Limiares simples e explícitos."""
    f: list[str] = []
    w: list[str] = []
    ok = lambda k: not pd.isna(r[k])  # noqa: E731
    financeira = bool(r["financeira"])

    if ok("roe"):
        if r["roe"] >= 15:
            f.append(f"Rentabilidade alta: ROE de {fmt(r['roe'], 'pct')}{_vs_setor(df, r, 'roe')}.")
        elif r["roe"] < 8:
            w.append(f"Rentabilidade baixa: ROE de {fmt(r['roe'], 'pct')}{_vs_setor(df, r, 'roe')}.")
    if ok("roic") and not financeira:
        if r["roic"] >= 15:
            f.append(f"Capital bem empregado: ROIC de {fmt(r['roic'], 'pct')}.")
        elif r["roic"] < 8:
            w.append(f"Retorno sobre o capital investido fraco: ROIC de {fmt(r['roic'], 'pct')}.")
    if ok("mrg_liq") and not financeira:
        if r["mrg_liq"] < 0:
            w.append(f"Dá prejuízo: margem líquida de {fmt(r['mrg_liq'], 'pct')}.")
        elif r["mrg_liq"] >= 15:
            f.append(f"Margem líquida confortável: {fmt(r['mrg_liq'], 'pct')}{_vs_setor(df, r, 'mrg_liq')}.")
        elif r["mrg_liq"] < 5:
            w.append(f"Margem líquida apertada: {fmt(r['mrg_liq'], 'pct')}{_vs_setor(df, r, 'mrg_liq')}.")
    if financeira and ok("lucro_12m") and r["lucro_12m"] <= 0:
        w.append("Lucro líquido dos últimos 12 meses não é positivo.")

    if not financeira:
        d = r["div_liq_ebitda"]
        if ok("div_liq_ebitda"):
            if d < 0:
                f.append("Caixa líquido: tem mais caixa do que dívida.")
            elif d <= 1.5:
                f.append(f"Endividamento baixo: Dív.Líq/EBITDA de {fmt(d, 'x')}.")
            elif d > 3:
                w.append(f"Alavancagem elevada: Dív.Líq/EBITDA de {fmt(d, 'x')}{_vs_setor(df, r, 'div_liq_ebitda')}.")
        elif pd.notna(r["div_liquida"]) and r["div_liquida"] > 0:
            w.append("Tem dívida líquida, mas o EBITDA não é positivo: sem folga para pagá-la.")
        if ok("liq_corr"):
            if r["liq_corr"] >= 1.5:
                f.append(f"Folga no curto prazo: liquidez corrente de {fmt(r['liq_corr'], 'x')}.")
            elif r["liq_corr"] < 1:
                w.append(f"Aperto no curto prazo: liquidez corrente de {fmt(r['liq_corr'], 'x')} (abaixo de 1).")

    if ok("cresc_rec_5a"):
        if r["cresc_rec_5a"] >= 10:
            f.append(f"Receita crescendo {fmt(r['cresc_rec_5a'], 'pct')} ao ano em 5 anos.")
        elif r["cresc_rec_5a"] < 0:
            w.append(f"Receita encolheu: {fmt(r['cresc_rec_5a'], 'pct')} ao ano em 5 anos.")
    if ok("dy") and r["dy"] >= 6:
        f.append(f"Boa remuneração ao acionista: dividend yield de {fmt(r['dy'], 'pct')}.")

    # estrutura / liquidez de negociação / classe da ação
    if ok("liq_2m") and r["liq_2m"] < 1_000_000:
        w.append(f"Pouca liquidez na bolsa: {regras.fmt_brl_abrev(r['liq_2m'])}/dia.")
    tipo = r["tipo"] if isinstance(r["tipo"], str) else ""
    if "NM" in tipo.split():
        f.append("Novo Mercado: só ações ON e tag along de 100% — boa governança para o sócio minoritário.")
    elif tipo.split()[:1] in (["PN"], ["PNA"], ["PNB"], ["PNC"]):
        w.append("Ação preferencial: sem direito a voto, e o tag along pode ser menor que 100%.")

    # valuation
    if ok("pl"):
        m = _med(df, r, "pl")
        if r["pl"] <= 0:
            w.append("Sem lucro nos últimos 12 meses: P/L não se aplica.")
        elif r["pl"] <= 10 and (pd.isna(m) or r["pl"] < m):
            f.append(f"Preço baixo frente ao lucro: P/L de {fmt(r['pl'], 'x')}{_vs_setor(df, r, 'pl')}.")
        elif r["pl"] > 25 or (not pd.isna(m) and r["pl"] > 1.5 * m and r["pl"] > 15):
            w.append(f"Preço exigente frente ao lucro: P/L de {fmt(r['pl'], 'x')}{_vs_setor(df, r, 'pl')}.")
    if ok("pvp") and r["pvp"] > 0 and ok("roe"):
        if r["pvp"] < 1 and r["roe"] >= 10:
            f.append(f"Negocia abaixo do patrimônio (P/VP {fmt(r['pvp'], 'x')}) com ROE de {fmt(r['roe'], 'pct')}.")
        elif r["pvp"] > 3 and r["roe"] < 20:
            w.append(f"Paga-se muito pelo patrimônio (P/VP {fmt(r['pvp'], 'x')}) para um ROE de {fmt(r['roe'], 'pct')}.")

    # histórico (CVM)
    if h is not None and len(h) >= 5:
        lucro = h["lucro_ctrl"].fillna(h["lucro"])
        n, pos = len(h), int((lucro > 0).sum())
        if pos == n:
            f.append(f"Lucro em todos os {n} anos analisados ({int(h['ano'].iloc[0])}–{int(h['ano'].iloc[-1])}).")
        elif pos <= 0.7 * n:
            w.append(f"Lucro irregular: prejuízo em {n - pos} dos últimos {n} anos.")
        if lucro.iloc[0] > 0 and lucro.iloc[-1] > 0 and n >= 5:
            cagr = ((lucro.iloc[-1] / lucro.iloc[0]) ** (1 / (n - 1)) - 1) * 100
            if cagr >= 10:
                f.append(f"Lucro crescendo {fmt(cagr, 'pct')} ao ano no período.")
            elif cagr < 0:
                w.append(f"Lucro menor hoje que no início do período ({fmt(cagr, 'pct')} ao ano).")
        ult5 = h["roe"].tail(5).dropna()
        if len(ult5) == 5 and (ult5 >= 12).all():
            f.append("ROE acima de 12% em cada um dos últimos 5 anos: rentabilidade consistente.")
        selo = consistencia.avaliar(h, financeira)
        if selo["selo_n"] >= 3:
            if selo["selo_ok"] >= selo["selo_n"] - 1:
                f.append(f"Selo de consistência alto: passa em {selo['selo_ok']} de {selo['selo_n']} testes de história.")
            elif selo["selo_ok"] <= 1:
                w.append(f"Histórico pouco consistente: passa em só {selo['selo_ok']} de {selo['selo_n']} testes de história.")

    return f[:MAX_PONTOS], w[:MAX_PONTOS]


# ------------------------------------------------------------------ perfil do negócio (Claude)
class ErroIA(RuntimeError):
    pass


_TXT = {"type": "string"}
_LISTA = {"type": "array", "items": {"type": "string"}}

SCHEMA = {
    "type": "object",
    "properties": {
        "o_que_faz": {"type": "string", "description": "2 a 3 frases: o que a empresa faz e como ganha dinheiro. "
                                                      "A 1ª frase deve resumir tudo sozinha."},
        "segmentos": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "properties": {"nome": _TXT, "peso": _TXT},
            "required": ["nome", "peso"]},
            "description": "2 a 4 linhas de negócio, só o nome e o peso ('principal', 'relevante', 'pequeno')."},
        "onde_atua": {"type": "string", "description": "1 frase: regiões e mercados onde atua."},
        "como_atua": {"type": "string", "description": "1 a 2 frases: modelo de negócio e de onde vem a margem."},
        "posicao_mercado": {"type": "string", "description": "1 a 2 frases: posição no ranking (ex.: '2º maior banco "
                                                            "privado, 4º no total por ativos') e participação de mercado "
                                                            "em % no Brasil e no mundo quando houver fonte confiável "
                                                            "(cite o ano e a fonte, ex.: 'Omdia, 2025'); sem fonte, "
                                                            "não invente o número. Diga se o mercado cresce (estrela, "
                                                            "vaca leiteira…)."},
        "concorrentes": {"type": "string", "description": "Os 2 a 4 principais concorrentes, só os nomes."},
        "fosso": {"type": "string", "description": "1 a 2 frases: a vantagem competitiva (custo, cativação do "
                                                  "cliente, escala, regulação) e o que ameaça o negócio "
                                                  "(rivalidade, substitutos, poder de clientes/fornecedores)."},
        "controle": {"type": "string", "enum": ["estatal", "dono", "corporation", "incerto"],
                     "description": "estatal = governo controla; dono = controlador/família/fundador definido; "
                                    "corporation = capital pulverizado, sem controlador; incerto = não sabe."},
        "controle_detalhe": {"type": "string", "description": "Poucas palavras: quem controla."},
        "protecao": {"type": "string", "enum": ["alta", "média", "baixa", "incerto"],
                     "description": "Quão protegida é a receita: alta = contratos/concessões longos com receita "
                                    "garantida (ex.: transmissão de energia, rodovias) ou fosso muito grande; média = "
                                    "tarifa regulada, contratos médios ou vantagem competitiva clara; baixa = "
                                    "concorrência aberta, preço de commodity ou demanda cíclica. Seja conservador: "
                                    "na dúvida, use a categoria mais baixa."},
        "protecao_motivo": {"type": "string", "description": "1 frase curta justificando 'protecao'."},
        "pontos_fortes": {**_LISTA, "description": "2 a 3 pontos fortes do negócio, frases curtas."},
        "pontos_fracos": {**_LISTA, "description": "2 a 3 pontos fracos ou riscos principais, frases curtas."},
        "vs_setor": {"type": "string", "description": "2 frases comparando com o setor, usando os indicadores, a "
                                                     "mediana e o histórico fornecidos."},
        "sintese": {"type": "string", "description": "2 frases: o que é preciso acreditar para ser sócio por 10 "
                                                    "anos e o que quebraria essa tese. Sem recomendar."},
    },
    "additionalProperties": False,
}
SCHEMA["required"] = list(SCHEMA["properties"])

# Campos que todo resumo precisa ter (resumos sem eles são "formato antigo" e entram nos pendentes).
CAMPOS_NOVOS = ("segmentos", "onde_atua", "como_atua", "posicao_mercado", "concorrentes", "fosso", "controle",
                "protecao", "vs_setor", "sintese")
TAMANHO_ALVO = 300  # palavras no total, aproximadamente: visão geral para decidir se vale estudar a fundo

SISTEMA = (
    "Você é um analista de ações brasileiras que escreve para um investidor de longo prazo (buy and hold, "
    "mentalidade de sócio, no estilo do Canal do Holder). O objetivo é uma VISÃO GERAL: em cerca de "
    f"{TAMANHO_ALVO} palavras no total, o leitor entende o que a empresa é e decide se vale estudá-la a fundo. "
    "Seja direto, use frases curtas e linguagem simples, sem repetir a mesma ideia em dois campos.\n"
    "Regras:\n"
    "- Use apenas o que você sabe com segurança. Se não reconhecer a empresa ou tiver dúvida, diga isso em "
    "'o_que_faz', use 'incerto' nos campos de escolha e deixe as listas vazias. Não invente.\n"
    "- Não cite números da empresa (receita, lucro) a menos que tenha certeza; os números de 'vs_setor' vêm só "
    "dos dados fornecidos no pedido.\n"
    "- Em 'posicao_mercado' seja específico: posição no ranking (1º, 2º, 3º…) e participação de mercado em % no "
    "Brasil e no mundo, com ano e fonte, quando houver dado confiável; sem fonte, diga só a posição.\n"
    "- Não dê recomendação de compra ou venda.\n"
    "- Tipo de controle: 'estatal' se o governo (União, estado ou município) controla; 'dono' se há controlador "
    "definido (família, fundador, grupo, fundo); 'corporation' se o capital é pulverizado, sem controlador.\n"
    "- Bancos e seguradoras: em 'vs_setor' NÃO use Dív.Líq/EBITDA nem EV/EBITDA; compare por ROE, P/L, P/VP, "
    "dividend yield e constância do lucro."
)


def pedido_ia(r: pd.Series, contexto: str = "") -> str:
    """Texto do pedido: dados públicos da empresa e, opcionalmente, os indicadores vs setor."""
    base = (f"Empresa: {r['empresa']}\nTicker: {r['ticker']}\nTipo da ação: {r['tipo']}\n"
            f"Setor: {r['setor']}\nSubsetor: {r['subsetor']}\n")
    return base + (f"\nIndicadores (empresa | mediana do setor | % do setor que supera):\n{contexto}\n" if contexto else "") + \
        "\nFaça o perfil do negócio desta empresa listada na B3."


def contexto_setor(df: pd.DataFrame, r: pd.Series) -> str:
    """Linhas 'indicador: valor | mediana | percentil' usadas em 'vs_setor'."""
    setor = r["setor"] if isinstance(r["setor"], str) else None
    linhas = []
    for k, ind in regras.INDICADORES.items():
        if k == "liq_2m" or (r.get("financeira") and k in regras.NAO_SE_APLICAM_A_FINANCEIRAS):
            continue
        v = r.get(k)
        if v is None or pd.isna(v):
            continue
        med = regras.mediana_setor(df, setor, k) if setor else np.nan
        pc = regras.percentil_no_setor(df, setor, k, v) if setor else np.nan
        linhas.append(f"{ind.rotulo}: {fmt(v, ind.tipo)} | {fmt(med, ind.tipo)} | "
                      + ("—" if pd.isna(pc) else f"{pc:.0f}%"))
    return "\n".join(linhas)


def gerar_perfil_ia(r: pd.Series, cliente=None, contexto: str = "") -> dict:
    """Pede ao Claude um perfil qualitativo. Envia apenas dados públicos (nome, ticker, setor, indicadores)."""
    import anthropic  # import tardio: o app funciona sem o pacote/chave

    cliente = cliente or anthropic.Anthropic()
    pedido = pedido_ia(r, contexto)
    try:
        resp = cliente.beta.messages.create(
            model=MODELO_IA, max_tokens=8000, system=SISTEMA,
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            messages=[{"role": "user", "content": pedido}],
        )
    except anthropic.AuthenticationError as e:
        raise ErroIA("Chave da API inválida. Defina ANTHROPIC_API_KEY (veja o README).") from e
    except anthropic.RateLimitError as e:
        raise ErroIA("Limite de uso da API atingido. Tente novamente em instantes.") from e
    except anthropic.APIConnectionError as e:
        raise ErroIA("Sem conexão com a API da Anthropic.") from e
    except anthropic.APIStatusError as e:
        raise ErroIA(f"A API recusou o pedido ({e.status_code}): {e.message}") from e
    except TypeError as e:  # SDK não achou credencial nenhuma
        raise ErroIA("Nenhuma credencial da Anthropic encontrada. Defina ANTHROPIC_API_KEY (veja o README).") from e

    if resp.stop_reason == "refusal":
        raise ErroIA("O modelo recusou gerar este resumo.")
    if resp.stop_reason == "max_tokens":
        raise ErroIA("A resposta foi cortada antes de terminar. Tente de novo.")
    texto = next((b.text for b in resp.content if b.type == "text"), "")
    try:
        bruto = json.loads(texto)
    except json.JSONDecodeError as e:
        raise ErroIA("Resposta do modelo não veio no formato esperado.") from e
    return normalizar(bruto)


def normalizar(bruto: dict) -> dict:
    """Garante o formato (strings e listas de strings) antes de guardar/exibir. Campos desconhecidos são descartados."""
    txt = lambda v: str(v).strip() if isinstance(v, (str, int, float)) else ""  # noqa: E731
    lista = lambda v: [str(x).strip() for x in v if str(x).strip()] if isinstance(v, list) else []  # noqa: E731
    escolha = lambda v, ops: v if v in ops else "incerto"  # noqa: E731
    segs = bruto.get("segmentos") if isinstance(bruto.get("segmentos"), list) else []
    segs = [{"nome": txt(x.get("nome", "")), "peso": txt(x.get("peso", ""))} for x in segs if isinstance(x, dict)]
    concorrentes = bruto.get("concorrentes", "")
    return {
        "o_que_faz": txt(bruto.get("o_que_faz", "")),
        "segmentos": [x for x in segs if x["nome"]],
        "onde_atua": txt(bruto.get("onde_atua", "")),
        "como_atua": txt(bruto.get("como_atua", "")),
        "posicao_mercado": txt(bruto.get("posicao_mercado", "")),
        "concorrentes": "; ".join(lista(concorrentes)) if isinstance(concorrentes, list) else txt(concorrentes),
        "fosso": txt(bruto.get("fosso", "")),
        "controle": escolha(bruto.get("controle"), ("estatal", "dono", "corporation")),
        "controle_detalhe": txt(bruto.get("controle_detalhe", "")),
        "protecao": escolha(bruto.get("protecao"), ("alta", "média", "baixa")),
        "protecao_motivo": txt(bruto.get("protecao_motivo", "")),
        "pontos_fortes": lista(bruto.get("pontos_fortes")),
        "pontos_fracos": lista(bruto.get("pontos_fracos")),
        "vs_setor": txt(bruto.get("vs_setor", "")),
        "sintese": txt(bruto.get("sintese", "")),
    }


def palavras(perfil: dict) -> int:
    """Tamanho do resumo em palavras (para conferir o alvo de ~TAMANHO_ALVO)."""
    partes = [v for k, v in perfil.items() if not k.startswith("_") and isinstance(v, str)
              and k not in ("controle", "protecao")]
    partes += [x for k in ("pontos_fortes", "pontos_fracos") for x in perfil.get(k, [])]
    partes += [f"{x['nome']} {x['peso']}" for x in perfil.get("segmentos", [])]
    return sum(len(p.split()) for p in partes)


def completo(perfil: dict | None) -> bool:
    """True se o resumo já tem os campos da versão atual (senão precisa ser refeito)."""
    return bool(perfil) and all(perfil.get(c) not in (None, "", [], {}) for c in CAMPOS_NOVOS)
