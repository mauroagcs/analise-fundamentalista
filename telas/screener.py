"""Tela 1 — Screener: tabela filtrável com preset 'Filtro Sócio'."""
from __future__ import annotations

import pandas as pd
import streamlit as st

import db
import holder
import regras
import ui
from regras import INDICADORES

# Colunas da tabela, na ordem de exibição: (coluna, rótulo, formato)
COLUNAS = [
    ("cotacao", "Cotação (R$)", "%.2f"), ("pl", "P/L", "%.1f"), ("pvp", "P/VP", "%.2f"),
    ("dy", "Div. Yield (%)", "%.1f"), ("roe", "ROE (%)", "%.1f"), ("roic", "ROIC (%)", "%.1f"),
    ("mrg_liq", "Mrg. Líq. (%)", "%.1f"), ("mrg_ebit", "Mrg. EBIT (%)", "%.1f"),
    ("div_liq_ebitda", "Dív.Líq/EBITDA", "%.2f"), ("div_bruta_pl", "Dív.Bruta/PL", "%.2f"),
    ("liq_corr", "Liq. Corrente", "%.2f"), ("liq_mi", "Liquidez (R$ mi/dia)", "%.1f"),
    ("cresc_rec_5a", "Cresc. Rec. 5a (%)", "%.1f"),
    # Consistência (histórico CVM de até 10 anos): vazias até baixar o histórico
    ("selo_ok", "Consistência (0–5)", "%.0f"), ("anos_lucro", "Anos c/ lucro", "%.0f"),
    ("cagr_lucro", "Cresc. lucro (% a.a.)", "%.1f"), ("roe_min5", "ROE mín. 5a (%)", "%.1f"),
    # Holder (histórico CVM)
    ("h_selo_ok", "Selo Holder (0–5)", "%.0f"), ("rf_ebitda_5a", "Juros/EBITDA 5a (%)", "%.1f"),
    ("cagr_rec5", "Receita 5a (% a.a.)", "%.1f"), ("cagr_ebitda5", "EBITDA 5a (% a.a.)", "%.1f"),
    ("fco_ebitda5", "Caixa/EBITDA 5a (%)", "%.0f"), ("payout5", "Payout 5a (%)", "%.0f"),
    ("capex_fco5", "CAPEX/FCO 5a (%)", "%.0f"),
]
# Indicadores com faixa mín/máx (liquidez é filtrada à parte).
FAIXAS = ["pl", "pvp", "dy", "roe", "roic", "mrg_liq", "mrg_ebit", "div_liq_ebitda",
          "div_bruta_pl", "liq_corr", "cresc_rec_5a", "psr", "ev_ebitda"]


def _faixas(df: pd.DataFrame) -> pd.Series:
    """Desenha os campos mín/máx e devolve a máscara resultante."""
    mask = pd.Series(True, index=df.index)
    cols = st.columns(3)
    for i, k in enumerate(FAIXAS):
        ind = INDICADORES[k]
        with cols[i % 3]:
            st.caption(ind.rotulo, help=ind.ajuda or None)
            a, b = st.columns(2)
            passo = 0.5 if ind.tipo == "x" else 1.0
            mn = a.number_input("mín", value=None, step=passo, placeholder="mín",
                                key=f"min_{k}", label_visibility="collapsed")
            mx = b.number_input("máx", value=None, step=passo, placeholder="máx",
                                key=f"max_{k}", label_visibility="collapsed")
            if mn is not None:
                mask &= df[k] >= mn
            if mx is not None:
                mask &= df[k] <= mx
    return mask


def render() -> None:
    st.title("🔎 Screener")
    if ui.sem_dados():
        return
    df = ui.dados().copy()
    df["liq_mi"] = df["liq_2m"] / 1e6
    favs = set(db.ler_favoritas()["ticker"])

    # --- linha principal de filtros
    c1, c1b, c1c, c2, c3 = st.columns([1.3, 1.3, 1.2, 2, 2.6])
    socio = c1.toggle("🤝 Filtro Sócio", help="Pré-seleciona empresas com cara de sociedade de longo prazo.")
    filtro_holder = c1b.toggle("🧭 Filtro Holder", help="Método do Canal do Holder: ON, não estatal, juros ≤ 25% do "
                               "EBITDA (5 anos). Bancos e seguradoras ficam de fora.")
    sem_estatais = c1c.toggle("🚫🏛️ Sem estatais", help="Esconde estatais (tipo de controle vem do resumo de IA "
                              "ou de uma lista de estatais conhecidas).")
    busca = c2.text_input("Buscar", placeholder="ticker ou nome da empresa", label_visibility="collapsed")
    setores = sorted(df["setor"].dropna().unique())
    setores_sel = c3.multiselect("Setor", setores, placeholder="Todos os setores",
                                 label_visibility="collapsed")
    top = c3.selectbox("Top do setor", [0, 1, 2, 3], format_func=lambda n: "Todas as posições no setor"
                       if n == 0 else "Só a melhor do setor" if n == 1 else f"Top {n} do setor",
                       label_visibility="collapsed",
                       help="Melhores empresas de cada setor por uma nota de qualidade (0–100) comparada às do mesmo "
                            "setor: ROIC típico de 5 anos 30% (bancos: ROE), participação no setor 30%, crescimento "
                            "15%, dívida 15%, selo de consistência 15% e margem 5%. Menos de 1% do setor: fora.")
    tier_max = c3.selectbox("Tier Holder", [0, 1, 2, 3], format_func=lambda n: "Qualquer Tier Holder" if n == 0
                            else f"Tier Holder até {n}", label_visibility="collapsed",
                            help="Tier Holder (estimado): a tier list de risco do Holder virou fórmula. Risco = 40% "
                                 "previsibilidade do lucro + 35% complexidade + 25% governança, +15 se estatal. "
                                 "Tier 1 = menor risco. Não muda a posição no setor.")

    mask = pd.Series(True, index=df.index)

    if socio:
        with st.expander("Critérios do Filtro Sócio (ajustáveis)", expanded=False):
            a, b, c, d = st.columns(4)
            liq = a.number_input("Liquidez mínima (R$/dia)", value=1_000_000.0, step=250_000.0, min_value=0.0)
            cons = int(a.number_input(
                "Exigir consistência (selo ≥)", value=0, min_value=0, max_value=5, step=1,
                help="0 = não exige. O selo conta quantos dos 5 testes de história a empresa passa."))
            roic5 = b.number_input("ROIC típico 5 anos ≥ (%)", value=12.0, step=1.0,
                                   help="Mediana do ROIC nos 5 últimos balanços anuais (CVM).")
            roic_h = b.number_input("ROIC hoje ≥ (%)", value=10.0, step=1.0)
            red = c.number_input("Desconto para utilities (p.p.)", value=4.0, step=1.0,
                                 help="Energia, saneamento e gás: retorno menor, porém estável.")
            roe_f = c.number_input("Bancos: ROE típico 5 anos ≥ (%)", value=15.0, step=1.0)
            dmax = d.number_input("Dív.Líq/EBITDA máx.", value=3.0, step=0.5)
            dprot = d.number_input("… receita protegida", value=4.0, step=0.5,
                                   help="Utilities, rodovias, ferrovias e empresas com proteção 'média' no resumo de IA.")
            dalta = d.number_input("… proteção alta", value=5.0, step=0.5,
                                   help="Resumo de IA com proteção 'alta': contratos longos ou fosso muito grande.")
            p = regras.ParametrosSocio(liq_min=liq, roic_min=roic5, roic_min_hoje=roic_h, reducao_utilities=red,
                                       roe_min_fin=roe_f, div_max=dmax, div_max_protegida=dprot, div_max_alta=dalta,
                                       consistencia_min=cons)
        st.caption(f"Só ações **ON (final 3)** · liquidez ≥ {regras.fmt_brl_abrev(p.liq_min)}/dia · "
                   f"**lucro nos 5 últimos anos** e nos 12 meses · **ROIC típico de 5 anos ≥ {p.roic_min:g}%** e hoje "
                   f"≥ {p.roic_min_hoje:g}% (−{p.reducao_utilities:g} p.p. em utilities; bancos e seguradoras: ROE ≥ "
                   f"{p.roe_min_fin:g}%) · **Dív.Líq/EBITDA < {p.div_max:g}** hoje e em 4 dos 5 últimos anos "
                   f"(< {p.div_max_protegida:g} com receita protegida, < {p.div_max_alta:g} com proteção alta)."
                   + (f" Consistência: selo ≥ {p.consistencia_min}." if p.consistencia_min else ""))
        mask &= regras.passa_filtro_socio(df, p)

    if filtro_holder:
        st.caption(f"Só ações **ON (final 3)** · **não estatais** · resultado financeiro ≤ {holder.RF_EBITDA_MAX:g}% do "
                   "EBITDA (somando os 5 últimos anos) · sem bancos e seguradoras. Alertas (não eliminam) e selo "
                   "Holder aparecem na análise individual.")
        h_min = st.slider("Selo Holder mínimo", 0, 5, 0, help="Quantos dos 5 testes do Holder a empresa passa: "
                          "receita e EBITDA acima da inflação, juros, dívida até 4x e caixa operacional.")
        mask &= holder.passa(df)
        if h_min:
            mask &= df["h_selo_ok"] >= h_min
    if top:
        mask &= df["pos_setor"] <= top
    if tier_max:
        mask &= df["h_tier"] <= tier_max
    if sem_estatais:
        mask &= df["controle"] != "estatal"

    with st.expander("Filtros por indicador (faixas mín/máx)"):
        l1, l2 = st.columns([1, 3])
        liq_min = l1.number_input("Liquidez mínima (R$/dia)", value=0.0, step=100_000.0, min_value=0.0)
        l2.caption("Deixe em branco para não limitar. Ações sem o dado são excluídas quando há limite.")
        on_only = l1.checkbox("Somente ON (final 3)")
        h1, h2, h3 = st.columns(3)
        h1.caption("Consistência (histórico CVM)", help="Selo de 0 a 5: quantos testes de história a empresa passa.")
        selo_min = h2.number_input("Selo mínimo", value=None, min_value=0, max_value=5, step=1, placeholder="selo ≥")
        lucro_min = h3.number_input("Anos com lucro (mín.)", value=None, min_value=0, max_value=10, step=1,
                                    placeholder="anos ≥")
        mask &= _faixas(df)
        if selo_min is not None:
            mask &= df["selo_ok"] >= selo_min
        if lucro_min is not None:
            mask &= df["anos_lucro"] >= lucro_min
    if liq_min:
        mask &= df["liq_2m"] >= liq_min
    if on_only:
        mask &= df["ticker"].str.fullmatch(regras.PADRAO_ON)
    if setores_sel:
        mask &= df["setor"].isin(setores_sel)
    if busca:
        b = busca.strip()
        mask &= (df["ticker"].str.contains(b, case=False, regex=False)
                 | df["empresa"].fillna("").str.contains(b, case=False, regex=False))

    res = df[mask].sort_values("liq_2m", ascending=False).reset_index(drop=True)
    st.markdown(f"**{len(res)}** de {len(df)} ações")

    tabela = pd.DataFrame({
        "⭐": res["ticker"].isin(favs).map({True: "⭐", False: ""}),
        "Ticker": res["ticker"],
        "Empresa": res["empresa"],
        "Setor": res["setor"],
        "Pos. no setor": res["pos_setor"].map(lambda v: f"{int(v)}º" if v == v else "—"),
        "Nota no setor": res["nota_setor"],
        "Part. no setor (%)": res["part_setor"],
        "Tier Holder": res["h_tier"].map(lambda v: f"T{int(v)}" if v == v else "—")
        + res["h_sem_tag"].map(lambda v: " ⚠️" if v is True else ""),
        "Controle": res["controle"].map(holder.CONTROLES).fillna("?"),
        "Tipo": res["tipo_emp"].map(lambda t: holder.TIPOS[t].split(" (")[0] if isinstance(t, str) else "—"),
        **{rot: res[col] for col, rot, _ in COLUNAS},
        "Aviso": res["aviso"],
    })
    # Styler: mostra "—" onde falta o dado (o padrão do Streamlit exibiria "None") sem perder a ordenação numérica.
    formatos = {rot: "{:,.%sf}" % fmt[2] for _, rot, fmt in COLUNAS} | {"Nota no setor": "{:,.0f}", "Part. no setor (%)": "{:,.1f}"}
    estilizada = tabela.style.format(formatos, na_rep="—")
    evento = st.dataframe(estilizada, hide_index=True, width="stretch", height=520,
                          column_config={"⭐": st.column_config.TextColumn("⭐", width="small")},
                          on_select="rerun", selection_mode="multi-row", key="tabela_screener")

    sel = res.iloc[evento.selection.rows]["ticker"].tolist() if evento.selection.rows else []
    b1, b2, b3, b4 = st.columns([1.3, 1.5, 1.5, 3])
    b1.download_button("⬇️ CSV", tabela.to_csv(index=False, sep=";", decimal=","),
                       "screener.csv", "text/csv", disabled=res.empty)
    if sel:
        if b2.button(f"🏢 Analisar {sel[0]}", width="stretch"):
            ui.ir_para_analise(sel[0])
        if b3.button(f"⭐ Favoritar ({len(sel)})", width="stretch"):
            for t in sel:
                db.favoritar(t)
            st.rerun()
        if 2 <= len(sel) <= 5 and b4.button(f"⚖️ Comparar {len(sel)} ações"):
            st.session_state["comparar"] = sel
            st.switch_page(ui.PAGINAS["comparador"])
        elif len(sel) > 5:
            b4.caption("O comparador aceita até 5 ações.")
    else:
        b2.caption("Selecione linhas (caixa à esquerda) para analisar, favoritar ou comparar.")
