"""Relatório visual de uma execução do mapeador (HTML único, sem bibliotecas externas)."""
import base64
import html
import json
import os
import re
from collections import Counter
from urllib.parse import urlparse

CORES_PRODUTO = {
    "fibra": "#5b3cc4", "pos": "#e0457b", "controle": "#f08c2e", "pre": "#2e9e6b",
    "tv": "#2f7fd8", "fixo": "#7a7a7a", "indefinido": "#b0b0b0",
}
CORES_MOV = {
    "alta": "#2e9e6b", "portabilidade": "#2f7fd8", "migracao": "#f08c2e",
    "troca": "#e0457b", "alta (presumida)": "#9bd3b8",
}
NOMES = {"pos": "Pós", "pre": "Pré", "controle": "Controle", "fibra": "Fibra", "tv": "TV",
         "fixo": "Fixo", "indefinido": "Indefinido", "migracao": "Migração", "alta": "Alta",
         "portabilidade": "Portabilidade", "troca": "Troca de aparelho",
         "alta (presumida)": "Alta (presumida)"}

CSS = """
*{box-sizing:border-box}
body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;background:#f4f2fa;color:#1d1b26}
.wrap{max-width:1100px;margin:auto;padding:20px 16px 60px}
header.top{background:linear-gradient(135deg,#4a2ab8,#7b4fe0);color:#fff;border-radius:16px;padding:22px 22px 18px}
header.top h1{margin:0 0 6px;font-size:1.5em}
header.top .sub{opacity:.85;font-size:.9em;word-break:break-all}
.acoes{margin-top:14px}
.acoes a{display:inline-block;background:rgba(255,255,255,.18);color:#fff;text-decoration:none;
  padding:8px 14px;border-radius:999px;font-size:.9em;margin:4px 6px 0 0}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:18px 0}
.kpi{background:#fff;border-radius:14px;padding:14px 16px;box-shadow:0 1px 3px rgba(0,0,0,.06)}
.kpi .v{font-size:1.9em;font-weight:700;line-height:1.1}
.kpi .l{color:#6b6880;font-size:.85em;margin-top:4px}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:14px}
.box{background:#fff;border-radius:14px;padding:16px 18px;box-shadow:0 1px 3px rgba(0,0,0,.06);margin-bottom:14px}
.box h2{font-size:1.05em;margin:0 0 12px}
.bar{display:grid;grid-template-columns:130px 1fr 34px;align-items:center;gap:8px;margin:7px 0;font-size:.9em}
.bar .trilho{background:#eeeaf7;border-radius:6px;height:14px;overflow:hidden}
.bar .enche{height:100%;border-radius:6px}
.bar .n{text-align:right;font-weight:600}
table.mx{border-collapse:separate;border-spacing:4px;width:100%;font-size:.85em}
table.mx th{font-weight:600;color:#6b6880;text-align:center;padding:4px}
table.mx th.l{text-align:left}
table.mx td{text-align:center;border-radius:8px;padding:10px 4px;font-weight:700}
.tag{display:inline-block;padding:3px 10px;border-radius:999px;font-size:.8em;color:#fff;margin:0 4px 4px 0;font-weight:600}
.jornada{background:#fff;border-radius:14px;padding:16px 18px;margin-bottom:14px;box-shadow:0 1px 3px rgba(0,0,0,.06);
  border-left:6px solid var(--cor)}
.jornada .cab{display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;align-items:baseline}
.jornada h3{margin:0;font-size:1.05em}
.preco{font-weight:700;color:#4a2ab8;white-space:nowrap}
.cardtxt{color:#6b6880;font-size:.85em;margin:8px 0 10px}
.passos{display:flex;gap:6px;overflow-x:auto;padding-bottom:6px;align-items:flex-start}
.passo{flex:0 0 150px;text-align:center;font-size:.75em;color:#6b6880}
.passo img{width:150px;height:110px;object-fit:cover;object-position:top;border-radius:8px;border:1px solid #e3def0;display:block}
.passo .sem{width:150px;height:110px;border-radius:8px;background:#eeeaf7;display:flex;align-items:center;justify-content:center}
.passo b{display:block;color:#1d1b26;margin-top:4px}
.passo .url{word-break:break-all}
.seta{flex:0 0 auto;align-self:center;color:#b3abd0;font-size:1.4em;margin-top:-20px}
.fim{font-size:.8em;margin-top:6px;color:#6b6880}
.fim span{background:#f4f2fa;padding:2px 8px;border-radius:6px}
.filtros{margin:6px 0 14px}
.filtros button{border:1px solid #d7d0ee;background:#fff;border-radius:999px;padding:6px 12px;margin:3px 4px 3px 0;font-size:.85em;cursor:pointer}
.filtros button.on{background:#4a2ab8;color:#fff;border-color:#4a2ab8}
.vazio{color:#6b6880}
pre.mermaid{background:#fff;margin:0;min-width:600px;text-align:center}
@media print{.acoes,.filtros{display:none}body{background:#fff}.jornada,.box,.kpi{box-shadow:none;border:1px solid #ddd}}
"""


def _partes(texto, mapa):
    """'combo: fibra + tv' -> ['fibra','tv'];  'portabilidade / migracao' -> [...]"""
    t = texto.replace("combo:", "")
    return [p.strip() for p in re.split(r"[+/]", t) if p.strip()] or ["indefinido"]


def _nome(chave):
    return NOMES.get(chave, chave.capitalize())


def _cor(chave, mapa):
    return mapa.get(chave, "#8a84a3")


def _barras(contagem, mapa):
    if not contagem:
        return '<p class="vazio">Sem dados.</p>'
    maior = max(contagem.values())
    linhas = ""
    for k, n in contagem.most_common():
        larg = 100 * n / maior
        linhas += (f'<div class="bar"><span>{html.escape(_nome(k))}</span>'
                   f'<div class="trilho"><div class="enche" style="width:{larg:.0f}%;background:{_cor(k, mapa)}"></div></div>'
                   f'<span class="n">{n}</span></div>')
    return linhas


def _motivo(fim):
    f = (fim or "").lower()
    if "loja" in f:
        return "Entrou na loja"
    if "formul" in f:
        return "Pediu dados pessoais"
    if "sem botão" in f:
        return "Fim da navegação"
    if "limite" in f:
        return "Limite de passos"
    if "não mudou" in f:
        return "Botão sem efeito"
    if "erro" in f:
        return "Erro"
    return "Outro"


def _preco(texto):
    m = re.search(r"R\$\s?[\d.]+(?:,\d{2})?", texto or "")
    return m.group(0) if m else ""


def _img(pasta, rid, caminho, embutir):
    if not caminho:
        return ""
    nome = os.path.basename(caminho)
    arq = os.path.join(pasta, "prints", nome)
    if not os.path.exists(arq):
        return ""
    if embutir:
        with open(arq, "rb") as f:
            return "data:image/png;base64," + base64.b64encode(f.read()).decode()
    return f"/f/{rid}/prints/{nome}"


def gerar(base, rid, embutir=False):
    pasta = os.path.join(base, rid)
    try:
        with open(os.path.join(pasta, "jornadas.json"), encoding="utf-8") as f:
            jornadas = json.load(f)
    except (OSError, ValueError):
        jornadas = []
    urls = ""
    try:
        with open(os.path.join(pasta, "urls.txt"), encoding="utf-8") as f:
            urls = f.read().strip()
    except OSError:
        pass

    try:
        with open(os.path.join(pasta, "paginas.json"), encoding="utf-8") as f:
            paginas = json.load(f)
    except (OSError, ValueError):
        paginas = []

    prod, mov, motivos, matriz = Counter(), Counter(), Counter(), Counter()
    for j in jornadas:
        ps, ms = _partes(j["produto"], CORES_PRODUTO), _partes(j["movimento"], CORES_MOV)
        prod.update(ps)
        mov.update(ms)
        motivos[_motivo(j.get("fim"))] += 1
        for p in ps:
            for m in ms:
                matriz[(p, m)] += 1

    total = len(jornadas)
    combos = sum(1 for j in jornadas if j["produto"].startswith("combo"))
    media = (sum(j["num_passos"] for j in jornadas) / total) if total else 0
    n_paginas = len(paginas) or len({j["pagina_inicial"] for j in jornadas})

    kpis = f"""<div class="kpis">
<div class="kpi"><div class="v">{total}</div><div class="l">jornadas mapeadas</div></div>
<div class="kpi"><div class="v">{len(prod)}</div><div class="l">tipos de produto</div></div>
<div class="kpi"><div class="v">{sum(1 for j in jornadas if j.get("entrou_loja"))}</div><div class="l">chegaram na loja</div></div>
<div class="kpi"><div class="v">{combos}</div><div class="l">combos</div></div>
<div class="kpi"><div class="v">{media:.1f}</div><div class="l">passos em média</div></div>
<div class="kpi"><div class="v">{n_paginas}</div><div class="l">páginas da seção</div></div>
</div>"""

    # matriz produto x movimento
    cols = [m for m, _ in mov.most_common()]
    maior = max(matriz.values()) if matriz else 1
    tab = '<table class="mx"><tr><th class="l"></th>' + "".join(f"<th>{html.escape(_nome(c))}</th>" for c in cols) + "</tr>"
    for p, _ in prod.most_common():
        tab += f'<tr><th class="l">{html.escape(_nome(p))}</th>'
        for c in cols:
            n = matriz.get((p, c), 0)
            alfa = 0.12 + 0.88 * n / maior if n else 0
            cor = f"rgba(74,42,184,{alfa:.2f})" if n else "#f4f2fa"
            txt = "#fff" if alfa > 0.5 else "#1d1b26"
            tab += f'<td style="background:{cor};color:{txt}">{n or "·"}</td>'
        tab += "</tr>"
    tab += "</table>"

    # páginas da seção: quantas jornadas cada uma tem
    por_pagina = Counter(j["pagina_inicial"] for j in jornadas)
    repetidas = Counter(u for j in jornadas for u in j.get("tambem_em", []))
    lista_pag = ""
    for pg in paginas or [{"url": u, "origem": "", "botoes": n} for u, n in por_pagina.items()]:
        u = pg["url"]
        n = por_pagina.get(u, 0)
        extra = f' <span class="vazio">+{repetidas[u]} repetidas</span>' if repetidas.get(u) else ""
        lista_pag += (f'<div class="bar" style="grid-template-columns:1fr 34px"><span style="word-break:break-all">'
                      f'<a href="{html.escape(u)}" target="_blank" style="color:inherit">{html.escape(urlparse(u).path or "/")}</a>'
                      f'<br><span class="vazio" style="font-size:.85em">{html.escape(pg.get("origem", ""))}{extra}</span></span>'
                      f'<span class="n">{n}</span></div>')
    bloco_paginas = (f'<div class="box"><h2>Páginas da seção <span class="vazio" style="font-weight:400">'
                     f'(jornadas novas em cada uma)</span></h2>{lista_pag}</div>') if lista_pag else ""

    # fluxograma (o mesmo gerado no mapeamento)
    fluxo = ""
    try:
        with open(os.path.join(pasta, "jornadas.mmd"), encoding="utf-8") as f:
            mmd = f.read()
        if jornadas and "-->" in mmd:
            fluxo = (f'<div class="box"><h2>Fluxograma das jornadas</h2>'
                     f'<div class="vazio" style="font-size:.85em;margin-bottom:8px">Produto | movimento → páginas por onde a jornada passa. '
                     f'Arraste para os lados para ver tudo.</div>'
                     f'<div style="overflow-x:auto"><pre class="mermaid">{html.escape(mmd)}</pre></div></div>'
                     '<script type="module">import m from "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs";'
                     'm.initialize({startOnLoad:true,theme:"base",themeVariables:{primaryColor:"#eeeaf7",'
                     'primaryBorderColor:"#5b3cc4",lineColor:"#8a84a3",fontFamily:"system-ui"}});</script>')
    except OSError:
        pass

    # filtros por produto
    filtros = '<div class="filtros"><button class="on" data-f="*">Todas</button>' + "".join(
        f'<button data-f="{html.escape(p)}">{html.escape(_nome(p))}</button>' for p, _ in prod.most_common()) + "</div>"

    blocos = ""
    for j in jornadas:
        ps, ms = _partes(j["produto"], CORES_PRODUTO), _partes(j["movimento"], CORES_MOV)
        tags = "".join(f'<span class="tag" style="background:{_cor(p, CORES_PRODUTO)}">{html.escape(_nome(p))}</span>' for p in ps)
        tags += "".join(f'<span class="tag" style="background:{_cor(m, CORES_MOV)}">{html.escape(_nome(m))}</span>' for m in ms)
        tira = ""
        for i, p in enumerate(j["passos"]):
            src = _img(pasta, rid, p.get("print"), embutir)
            titulo = html.escape((p.get("h1") or p.get("titulo") or "")[:40])
            caminho = html.escape(urlparse(p["url"]).path or "/")
            figura = (f'<a href="{src}" target="_blank"><img src="{src}" loading="lazy" alt="passo {i+1}"></a>'
                      if src else '<div class="sem">sem print</div>')
            if i:
                tira += '<span class="seta">→</span>'
            tira += f'<div class="passo">{figura}<b>{i+1}. {titulo}</b><span class="url">{caminho}</span></div>'
        preco = _preco(j.get("card", ""))
        blocos += f"""<div class="jornada" data-p="{html.escape(' '.join(ps))}" style="--cor:{_cor(ps[0], CORES_PRODUTO)}">
<div class="cab"><h3>#{j['id']} · {html.escape(j['cta'])}</h3><span class="preco">{html.escape(preco)}</span></div>
<div style="margin-top:8px">{tags}</div>
<div class="cardtxt">{html.escape(j.get('card', '')[:200])}<br>
<span style="font-size:.9em">Página: {html.escape(urlparse(j.get('pagina_inicial', '')).path)}{' · também em ' + str(len(j.get('tambem_em', []))) + ' outra(s)' if j.get('tambem_em') else ''}</span></div>
<div class="passos">{tira or '<span class="vazio">Nenhum passo registrado.</span>'}</div>
{('<div class="fim">Destino na loja: <a href="' + html.escape(j["destino"]) + '" target="_blank" style="word-break:break-all">' + html.escape(j["destino"][:160]) + '</a></div>') if j.get("entrou_loja") else ''}
<div class="fim">Parou em: <span>{html.escape(_motivo(j.get('fim')))}</span> · {html.escape(j.get('fim', ''))}</div>
</div>"""

    acoes = "" if embutir else (f'<div class="acoes"><a href="/r/{rid}">← Execução</a>'
                                f'<a href="/relatorio/{rid}?baixar=1">Baixar relatório</a>'
                                f'<a href="javascript:print()">Imprimir / PDF</a></div>')
    corpo = f"""<div class="wrap">
<header class="top"><h1>Mapa de jornadas</h1>
<div class="sub">{html.escape(urls).replace(chr(10), '<br>')}</div>
<div class="sub">Execução {rid}</div>{acoes}</header>
{kpis}
<div class="grid2">
<div class="box"><h2>Produtos</h2>{_barras(prod, CORES_PRODUTO)}</div>
<div class="box"><h2>Movimentos</h2>{_barras(mov, CORES_MOV)}</div>
</div>
<div class="grid2">
<div class="box"><h2>Produto × movimento</h2>{tab if matriz else '<p class="vazio">Sem dados.</p>'}</div>
<div class="box"><h2>Onde as jornadas param</h2>{_barras(motivos, {})}</div>
</div>
{bloco_paginas}
{fluxo}
<h2 style="margin:22px 0 4px">Jornadas passo a passo</h2>
{filtros}
<div id="lista">{blocos or '<p class="vazio">Nenhuma jornada.</p>'}</div>
</div>
<script>
document.querySelectorAll('.filtros button').forEach(b => b.onclick = () => {{
  document.querySelectorAll('.filtros button').forEach(x => x.classList.toggle('on', x === b));
  const f = b.dataset.f;
  document.querySelectorAll('.jornada').forEach(j =>
    j.style.display = (f === '*' || j.dataset.p.split(' ').includes(f)) ? '' : 'none');
}});
</script>"""
    return f"""<!doctype html><html lang="pt-br"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Mapa de jornadas · {rid}</title><style>{CSS}</style></head><body>{corpo}</body></html>"""
