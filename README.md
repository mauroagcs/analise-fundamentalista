# 📊 Análise Fundamentalista — mentalidade de sócio

App local (Python + Streamlit) para analisar ações brasileiras no estilo do
[Fundamentus](https://www.fundamentus.com.br), focado em buy and hold.

## Como rodar

Requer Python 3.10+.

```bash
cd analise_fundamentalista
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

Abra <http://localhost:8501> no navegador. Na **primeira vez**:

1. Clique em **🔄 Atualizar dados** (barra lateral). Baixa os indicadores de todas as ações e o
   setor/dívida de cada uma — cerca de 1 minuto.
2. Abra **Histórico de 10 anos (CVM)** e clique em **⬇️ Baixar/atualizar histórico** (≈130 MB, ~20 s).
   Só é necessário para os gráficos de lucro, receita e endividamento. Refaça 1x por ano.

Depois disso o app funciona offline com o que está salvo. Para rodar os testes:
`python -m unittest discover -s tests`.

## Telas

| Tela | O que faz |
|---|---|
| 🔎 **Screener** | Tabela com busca, filtro por setor e faixas mín/máx de cada indicador; ordenação clicando no cabeçalho; exporta CSV. Selecione linhas para analisar, favoritar ou comparar. Botões **🤝 Filtro Sócio**, **🧭 Filtro Holder** e **Sem estatais** (veja abaixo); colunas de controle, tipo de empresa e métricas do Holder. |
| 🏢 **Análise individual** | **Resumo** (o que a empresa faz, diferenciais, pontos fortes e fracos), todos os indicadores (cada um comparado com a **mediana do setor**), checklist do Filtro Sócio, aba **Holder** (eliminatórios, alertas, selo, tipo de empresa, peso dos juros, CAPEX/caixa), histórico de receita/lucro/ROE/margem (até 10 anos), endividamento e posição no setor. |
| ⚖️ **Comparador** | 2 a 5 ações lado a lado; melhor valor de cada linha em destaque; gráficos por grupo de indicadores e evolução histórica. |
| ⭐ **Favoritas** | Ações agrupadas por setor, com notas pessoais, status nos dois filtros, selo de controle e aviso de **🧊 quarentena**. Salvas em SQLite local. |

### Resumo da empresa (aba 📝 Resumo)

- **📊 Pontos fortes e fracos pelos números:** sempre disponíveis, calculados localmente com regras fixas
  (ex.: ROE ≥ 15% é forte; Dív.Líq/EBITDA > 3 é fraco; classe da ação ON/Novo Mercado vs. PN) e comparados com a
  mediana do setor. Com o histórico CVM baixado, entram também consistência de lucro e ROE.
- **🧠 Resumo do negócio** (não existe nos dados do Fundamentus/CVM): uma **visão geral de ~300 palavras** para
  decidir se vale estudar a empresa a fundo. Mostra as 2 primeiras linhas; **Ler tudo** abre o resto: síntese da
  tese de sócio, linhas de negócio, onde e como atua, posição no mercado, concorrentes, vantagem competitiva e
  ameaças, **tipo de controle** (🏛️ estatal · 👤 empresa com dono · 🏢 corporation), **proteção da receita** (usada no
  limite de dívida do Filtro Sócio), comparação com o setor. A avaliação
  de "dá para entender?" fica com você. Pontos fortes e
  fracos do negócio aparecem junto dos pontos pelos números. Em bancos e seguradoras a comparação não usa
  Dív.Líq/EBITDA nem EV/EBITDA. Para ir a fundo, pergunte num chat ou pesquise.

#### Como os resumos são gerados (sem API paga): Claude Code, a cada trimestre

Os resumos são escritos pelo **Claude Code** (incluído na assinatura), gravados em `resumos.json` (versionado no git)
e no banco local, e vão para o celular na próxima publicação. Ciclo sugerido: depois dos resultados — **meados de
maio, agosto e novembro, e fim de fevereiro/março**. Um resumo vence em 90 dias (`DIAS_VALIDADE_RESUMO`).

Quais ações recebem resumo: as que passam no **Filtro Sócio**, no **Filtro Holder com selo Holder ≥ 4**, as com
**selo de consistência ≥ 4**, as **favoritas** do app do computador e `TICKERS_EXTRAS` (hoje `BBDC3`).

Peça ao Claude Code, dentro da pasta do projeto:

> Rode `python gerar_resumos.py --pendentes`, escreva os resumos das ações listadas no formato de `resumo.SCHEMA`
> (um JSON `{ticker: resumo}`), salve com `python gerar_resumos.py --salvar arquivo.json` e depois publique com
> `./publicar_site.sh`.

`python atualizar.py`, `python gerar_mobile.py` e `./publicar_site.sh` **avisam** (sem bloquear) quando há resumos
pendentes ou vencidos; `python gerar_resumos.py --status` mostra só a contagem. Nenhuma tarefa é agendada
automaticamente.

**Opcional (API paga):** o botão **Gerar resumo com IA** do app do computador continua existindo e usa a API da
Anthropic (`export ANTHROPIC_API_KEY="sk-ant-..."` antes de `streamlit run app.py`). Só são enviados nome, ticker,
tipo, setor e indicadores públicos.

Em qualquer caso o texto vem do conhecimento geral do modelo: **pode estar desatualizado ou impreciso** — confirme no
Formulário de Referência da empresa. No celular, uma ação sem resumo mostra: *"Esta ação ainda não tem resumo de
negócio. Peça ao Claude Code para gerar e publique de novo."*

### Filtro Holder (botão 🧭 no Screener, aba 🧭 Holder na ação)

Inspirado no método do Canal do Holder (Fábio Holder): 80% da análise está na DRE; interessa crescer receita e
EBITDA acima da inflação, não deixar os juros comerem o resultado e transformar EBITDA em caixa. **Valuation é
ignorado.** Fica em `holder.py` (limites como constantes no topo).

| | Regra |
|---|---|
| **Eliminatórios** | ação **ON** (final 3) · **não estatal** · **resultado financeiro ≤ 25% do EBITDA** (somando os 5 últimos anos, para um ano atípico não distorcer; ~10% é o ideal) · bancos e seguradoras ficam de fora ("analisar à parte") |
| **Alertas** (não eliminam) | Dív.Líq/EBITDA > 4 · menos de 8 anos de histórico ("se entrar, posição pequena") · caixa operacional de 5 anos < 60% do EBITDA de 5 anos · valor de mercado < R$ 1 bi (liquidez) |
| **Selo Holder (0–5)** | receita com CAGR de 5 anos acima da inflação (5,5% a.a. de referência) · juros ≤ 25% do EBITDA em 4 de 5 anos · EBITDA com CAGR acima da inflação · Dív.Líq/EBITDA ≤ 4 em 4 de 5 anos · caixa operacional positivo em 4 de 5 anos |
| **Tipo de empresa** | payout mediano de 5 anos: > 75% **dividendos**; 50–75% **crescimento moderado/lento**; 25–50% **crescimento rápido**; < 25% **crescimento acelerado**; **turnaround** se há prejuízo recente ou lucro caindo à metade. Junto vem o CAPEX/caixa operacional: ≥ ⅓ investe em crescimento; ≤ 10% madura (só repõe depreciação); > 100% investe com dívida ("acelerador no máximo") |
| **Só informativo** | margens (evolução), ROIC aproximado (evolução), destino do caixa livre (dividendos), Dív.Líq/PL; ROE aparece com a nota de que o Holder o considera inútil |

**Selos de controle** (🏛️/👤/🏢) aparecem no Screener, na ação e nas favoritas, com o filtro **Sem estatais**. A fonte
é o resumo do Claude; enquanto uma ação não tem resumo, só as estatais de uma lista conhecida (`ESTATAIS_CONHECIDAS`)
são marcadas, e o tipo aparece como "não identificado".

**🧊 Quarentena** (favoritas): a ação perdeu fundamento — prejuízo (12 meses ou último ano), juros acima de 25% do
EBITDA somando os últimos 5 anos ou selo Holder menor que o do ano anterior. Regra do Holder: parar de comprar e reavaliar (ou
vender aos poucos se a tese quebrou).

O resultado financeiro vem da conta 3.06 da DRE na CVM. Depois de atualizar o app, o histórico é baixado de novo
automaticamente (a tabela ganhou essa coluna).

### Consistência ao longo dos anos (selo ◆ 0–5)

Uma empresa boa não é a que teve um ano bom. Com o histórico da CVM (até 10 exercícios) o app avalia 5 testes
(`consistencia.py`; os limites são constantes no topo do arquivo):

| Teste | Regra |
|---|---|
| Lucro quase sempre | lucro positivo em todos os anos, com no máximo 1 prejuízo (mín. 8 anos de histórico) |
| Lucro crescente | mediana do lucro dos 3 últimos anos > a dos 3 primeiros |
| ROE alto | ROE ≥ 15% em ao menos 4 dos últimos 5 anos |
| Dívida controlada | Dív.Líq/EBITDA < 3 (ou caixa líquido) em ao menos 4 dos últimos 5 anos |
| Caixa operacional | caixa gerado pelas operações positivo em ao menos 4 dos últimos 5 anos |

Bancos e seguradoras não passam pelos dois últimos (selo de 0 a 3). O selo aparece como coluna no Screener (com
*Anos c/ lucro*, *Cresc. lucro* e *ROE mín. 5a*), pode ser usado como filtro e, no Filtro Sócio, como critério opcional
(**Exigir consistência**, desligado por padrão). Na aba **Histórico** da ação há também EBITDA, Dív.Líq/EBITDA, caixa
das operações vs. lucro, fluxo de caixa livre, dividendos pagos e payout. Dividendos e capex vêm do fluxo de caixa e
podem faltar em algumas empresas. Depois de atualizar o app, baixe o histórico de novo (barra lateral): ele agora
também relaciona cada ação à sua empresa na CVM.

### App no celular (PWA no GitHub Pages)

A prévia mobile também é publicada como **PWA** (instalável, abre offline), como um app de tela inicial:
**https://mauroagcs.github.io/analise-fundamentalista/**. No celular, abra o link e use *Adicionar à Tela de
Início*. O site fica na pasta `docs/` (Pages: branch `main`, pasta `/docs`) e é um retrato dos dados da última
publicação (a página mostra a data). Favoritas e notas ficam no navegador do aparelho.

Para atualizar o site com dados novos, um comando (precisa de `git` autenticado):

```bash
./publicar_site.sh      # atualizar.py -> gerar_mobile.py --site docs -> commit -> push
```

`python atualizar.py` atualiza o banco sem abrir o Streamlit (só baixa o que está velho; `--forcar` baixa tudo).
`python gerar_mobile.py --site PASTA` gera o site completo (HTML + manifest + service worker + ícones).

### Atualização automática (GitHub Actions)

`.github/workflows/atualizar.yml` roda todo dia às 22h17 (Brasília): baixa os dados (`atualizar.py`), gera o site
(`gerar_mobile.py --site docs`) e publica no GitHub Pages. O banco fica no cache do Actions entre as execuções.
Para rodar na hora: aba **Actions** > *Atualizar dados do app* > **Run workflow**. Os resumos de negócio continuam
sendo escritos pelo Claude Code e publicados com `resumos.json`. Antes de publicar pelo computador,
`publicar_site.sh` faz `git pull` para trazer as publicações automáticas.

### Prévia para celular (HTML)

```bash
python gerar_mobile.py                          # gera dados/app_mobile.html (um arquivo só, ~650 KB)
python -m http.server 8000 --directory dados    # opcional: serve na rede local
```

Abra `http://IP-DO-COMPUTADOR:8000/app_mobile.html` no celular (mesmo Wi-Fi), ou envie o arquivo para o celular.
Tem Screener (com Filtro Sócio), detalhe da ação (resumo, números vs. setor, histórico, setor), comparador e favoritas
com notas. É um **retrato** dos dados do banco no momento da geração: atualize no app e gere de novo. Funciona sem
internet, mas não busca cotações nem gera resumo de IA (mostra os já salvos). Favoritas, notas e comparador ficam
guardados só no navegador do celular. Se o celular abrir o arquivo numa visualização que bloqueia
armazenamento, a página avisa na aba Favoritas; servir por `http.server` resolve.

### Filtro Sócio 2.0 (padrão, ajustável na tela)

Olha **5 anos de balanço** (CVM), não só os últimos 12 meses, para não aprovar empresa que teve um ano bom:

- Somente ações **ON com final 3** (exclui PN, units e BDRs). O ticker pode ter dígito antes do final, como **B3SA3**
- Liquidez média ≥ **R$ 1 milhão/dia**
- **Lucro em todos os 5 últimos anos** e nos últimos 12 meses
- **ROIC típico (mediana) de 5 anos ≥ 12%** e ROIC de hoje ≥ 10% (**8% e 6%** em utilities: energia elétrica, água e
  saneamento, gás). ROIC no lugar do ROE porque o ROE sobe com dívida; o ROIC mede o retorno sobre todo o capital
  (patrimônio + dívida). O ROIC histórico é aproximado: EBIT × 0,66 / (patrimônio + dívida líquida)
- **Dív.Líq/EBITDA abaixo do limite hoje e em 4 dos 5 últimos anos**. Limite: **3** em geral; **4** com receita
  protegida (utilities, rodovias, ferrovias, ou proteção "média" no resumo de IA); **5** com proteção "alta" no resumo
  (contratos ou concessões longos, fosso muito grande). Caixa líquido conta como dívida zero; dívida sem EBITDA reprova
- Opcional: **Exigir consistência** (selo ◆ mínimo)

### Top do setor (🏆)

Filtro "Top 1 / Top 2 / Top 3" no Screener (computador e celular): as melhores empresas de cada setor por uma **nota
de qualidade de 0 a 100**. Cada indicador vira "% das empresas do mesmo setor que esta supera"; a participação entra
pelo valor:

| Componente | Peso |
|---|---|
| ROIC típico de 5 anos (bancos e seguradoras: ROE típico) | 30% |
| Participação no setor: fatia do lucro 12m do setor, como raiz(fatia ÷ fatia da líder) | 30% |
| Crescimento: receita em 5 anos (5%; bancos e seguradoras: não entra, segue a Selic) e lucro no período (10%), limitados a 15% ao ano | 15% |
| Dívida: Dív.Líq/EBITDA ÷ limite da empresa no Filtro Sócio (3, 4 ou 5; bancos e seguradoras: não entra) | 15% |
| Selo de consistência ◆ | 15% |
| Margem EBIT | 5% |

**Fica fora do ranking:** quem tem menos de 1% do lucro e da receita (bancos: patrimônio) do setor, porque crescer
rápido sobre base pequena é outro momento de empresa; holdings que repetiriam a controlada no mesmo setor (Itaúsa);
sem liquidez ≥ R$ 100 mil/dia; sem dados para 60% do peso (incluindo o retorno). ON e PN da mesma empresa dividem a
posição. Pesos e cortes em `regras.py` (`COMPONENTES_QUALIDADE`, `PESO_PARTICIPACAO`, `PARTICIPACAO_MIN`).

### Tier Holder (🎚️, estimado)

A tier list do Holder é por **risco de carregar a ação por muitos anos**, não por qualidade: Tier 1 é a base da
carteira, Tier 4 entra com peso pequeno. Aqui ela virou fórmula (`holder.tier_holder`), calibrada na tier list de
elétricas dele: mesmo tier em 4 de 10 (Engie, Alupar, Axia e Eneva), 1 tier de distância em CPFL, Taesa, Copel e
Cemig, 2 na Equatorial; a ISA leva o alerta de PN sem tag along, que o Holder elimina:

| Componente | Peso | Medida |
|---|---|---|
| Previsibilidade | 40% | Oscilação do lucro em torno da tendência em 10 anos (crescer de forma constante não conta como risco) |
| Complexidade | 35% | Quanto o lucro se descola do EBITDA ao longo dos anos (bancos: oscilação do ROE) e peso dos minoritários |
| Governança | 25% | ON Novo Mercado 0 · outras ON 25 · PN/unit com tag along 40 · unit 50 · PN sem tag along 75 |
| Estatal | +15 pontos | Penalidade de cerca de 1 tier, sem excluir |

Risco até 20 → **Tier 1**, até 35 → 2, até 55 → 3, acima → 4 (escala absoluta: um setor inteiro pode ficar sem Tier 1).
PN sem tag along conhecido ganha um alerta ⚠️ (o tag along das PN fora do Nível 2 vem de uma lista manual,
`holder.TAG_ALONG_PN`). Fica de fora o que não vira número: a confiança na gestão (ex.: Equatorial) e o
"dá para entender?", que é avaliação sua. Filtro "Tier Holder até X" no Screener; não muda a posição no setor.

### Bancos e seguradoras

Setores *Intermediários Financeiros* e *Previdência e Seguros* ficam marcados como
**"Analisar à parte"**. Dív.Líq/EBITDA e demais indicadores de dívida não são calculados nem
exigidos para eles. No Filtro Sócio o retorno é medido pelo **ROE** (típico de 5 anos ≥ 15% e hoje ≥ 12%), já que
ROIC não se aplica a banco.

## De onde vêm os dados

- **Fundamentus** (`resultado.php` e `detalhes.php`): cotação, múltiplos, ROE/ROIC, margens, liquidez,
  setor/subsetor, dívida bruta/líquida, EBIT. O cache fica em `dados/analise.db` (SQLite) com a data da
  última atualização. Setor e dívida só são re-baixados se tiverem mais de 15 dias
  (ou marcando a opção na barra lateral).
- **CVM** (dados abertos, DFP anual): histórico de 10 anos de receita, lucro, patrimônio, dívida, EBIT, resultado
  financeiro, D&A, caixa operacional, capex e dividendos.
  O Fundamentus só publica esse histórico como imagem, por isso a CVM.
- **Novidades das favoritas** (`eventos.py`, baixadas a cada `atualizar.py`): dividendos e JCP de
  `proventos.php` do Fundamentus (data com, valor por ação, pagamento) e comunicados do arquivo aberto IPE da CVM
  (fatos relevantes, avisos aos acionistas, bonificações, desdobramentos, grupamentos e comunicados sobre proventos
  ou operações relevantes, dos últimos 120 dias, com link para o documento). No celular aparecem na aba Favoritas
  (próximos pagamentos e novidades de 60 dias, com contador do que é novo) e na aba Proventos de cada ação.

## Notas e limitações

- **Dív.Líq/EBITDA** não vem pronta: é calculada como `Dív.Líq × (EV/EBITDA) / (EBIT × EV/EBIT)`
  (EBITDA = EV ÷ EV/EBITDA). Fica vazia se o EBITDA for ≤ 0 — e, nesse caso, a ação não passa no Filtro Sócio.
- A coluna de dívida do `resultado.php` hoje é **Dív.Líq/Patrimônio**; a **Dív.Bruta/PL** é calculada
  a partir da dívida bruta de `detalhes.php`.
- No Fundamentus, `0,00` significa "sem dado": o app trata como vazio. Ações sem negociação
  (liquidez 0) são ignoradas. Valores ausentes aparecem como `None` na tabela do screener.
- A mediana do setor exige ao menos 3 ações líquidas e conta cada ticker (PETR3 e PETR4 contam duas vezes).
- Histórico CVM: valores nominais, lucro dos controladores, dívida = empréstimos + debêntures.
  Exercícios fiscais fora do ano-calendário aparecem no ano em que terminam.
- Ferramenta de estudo, **não é recomendação de investimento**. Os dados podem ter erros ou atrasos.
  Seja gentil com o Fundamentus: não atualize em loop.

## Estrutura

```
app.py           navegação + barra lateral
fundamentus.py   scraping (resultado.php, detalhes.php)
cvm.py           histórico anual (DFP) da CVM
db.py            SQLite (cache, favoritas, histórico, resumos)
resumo.py        pontos fortes/fracos pelos números + formato e prompt do resumo de negócio
holder.py        Filtro Holder, selo Holder, alertas, tipo de empresa, controle, quarentena
gerar_resumos.py resumos feitos pelo Claude Code (lista pendentes, grava em resumos.json e no banco)
resumos.json     resumos de negócio versionados
regras.py        indicadores derivados, Filtro Sócio, medianas, formatação
ui.py            dados em cache, atualização, gráficos
telas/           screener, individual, comparador, favoritas
tests/           parsers (HTML real salvo) e regras
```
