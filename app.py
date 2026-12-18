"""Painel web do mapeador de jornadas (só biblioteca padrão)."""
import csv
import html
import io
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote

import relatorio

BASE = os.environ.get("BASE_SAIDA", "/app/saida")
PORTA = int(os.environ.get("PORTA", "8000"))
SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mapear_jornadas.py")
PROCS = {}  # id da execução -> Popen

CSS = """
body{font-family:system-ui,sans-serif;margin:0;padding:16px;max-width:900px;margin:auto;color:#222;background:#fafafa}
h1{font-size:1.4em}h2{font-size:1.15em;margin-top:1.6em}
textarea{width:100%;box-sizing:border-box;font-size:16px;padding:10px;border-radius:8px;border:1px solid #bbb}
button,.btn{display:inline-block;background:#5b3cc4;color:#fff;border:0;border-radius:8px;padding:12px 18px;
 font-size:16px;text-decoration:none;margin:4px 4px 4px 0}
.card{background:#fff;border:1px solid #ddd;border-radius:10px;padding:12px;margin:10px 0}
.tag{display:inline-block;padding:2px 8px;border-radius:12px;font-size:.85em;margin-right:4px}
.p{background:#e6ddff}.m{background:#d9f2e6}.ok{color:#18794e}.run{color:#b35c00}.err{color:#c62828}
pre{background:#111;color:#ddd;padding:10px;border-radius:8px;overflow-x:auto;font-size:12px;max-height:320px}
table{border-collapse:collapse;width:100%;font-size:14px}td,th{border-bottom:1px solid #ddd;padding:6px;text-align:left;vertical-align:top}
img{max-width:100%;border:1px solid #ddd;border-radius:6px}
.small{color:#666;font-size:.85em}
"""


def pagina(titulo, corpo, atualizar=False):
    meta = '<meta http-equiv="refresh" content="5">' if atualizar else ""
    return f"""<!doctype html><html lang="pt-br"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">{meta}
<title>{html.escape(titulo)}</title><style>{CSS}</style></head><body>{corpo}</body></html>"""


def execucoes():
    if not os.path.isdir(BASE):
        return []
    return sorted([d for d in os.listdir(BASE) if os.path.isdir(os.path.join(BASE, d))], reverse=True)


def status(rid):
    p = PROCS.get(rid)
    if p is not None and p.poll() is None:
        return "rodando"
    if os.path.exists(os.path.join(BASE, rid, "cancelado")):
        return "cancelado"
    if os.path.exists(os.path.join(BASE, rid, "jornadas.csv")):
        return "concluído"
    return "sem resultado"


def rid_valido(rid):
    return bool(re.fullmatch(r"\d{8}-\d{6}", rid or "")) and rid in execucoes()


def cancelar(rid):
    p = PROCS.get(rid)
    if p is None or p.poll() is not None:
        return False
    try:
        os.killpg(p.pid, signal.SIGTERM)   # encerra o script e o navegador que ele abriu
    except ProcessLookupError:
        pass
    try:
        p.wait(timeout=10)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
    with open(os.path.join(BASE, rid, "cancelado"), "w") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S"))
    return True


def excluir(rid):
    cancelar(rid)
    PROCS.pop(rid, None)
    shutil.rmtree(os.path.join(BASE, rid), ignore_errors=True)


def form_acao(acao, rid, texto, pergunta, estilo=""):
    return (f'<form method="post" action="/{acao}/{rid}" style="display:inline" '
            f'onsubmit="return confirm(\'{pergunta}\')"><button type="submit" style="{estilo}">{texto}</button></form>')


def alguma_rodando():
    return any(p.poll() is None for p in PROCS.values())


def ler_csv(rid):
    arq = os.path.join(BASE, rid, "jornadas.csv")
    if not os.path.exists(arq):
        return []
    with open(arq, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f, delimiter=";"))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def enviar(self, corpo, tipo="text/html; charset=utf-8", codigo=200, extra=None):
        dados = corpo if isinstance(corpo, bytes) else corpo.encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(dados)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(dados)

    def redirecionar(self, para):
        self.send_response(303)
        self.send_header("Location", para)
        self.end_headers()

    # ------------------------------------------------------------ GET
    def do_GET(self):
        caminho = self.path.split("?")[0]
        if caminho == "/":
            return self.inicio()
        if caminho.startswith("/r/"):
            return self.execucao(caminho[3:].strip("/"))
        if caminho.startswith("/f/"):
            return self.arquivo(caminho[3:])
        if caminho.startswith("/relatorio/"):
            rid = caminho[len("/relatorio/"):].strip("/")
            if rid not in execucoes():
                return self.enviar(pagina("404", "<p>Execução não encontrada.</p>"), codigo=404)
            if "baixar=1" in self.path:
                return self.enviar(relatorio.gerar(BASE, rid, embutir=True), extra={
                    "Content-Disposition": f'attachment; filename="relatorio-jornadas-{rid}.html"'})
            return self.enviar(relatorio.gerar(BASE, rid))
        if caminho.startswith("/zip/"):
            return self.zipar(caminho[5:].strip("/"))
        self.enviar(pagina("404", "<p>Não encontrado.</p>"), codigo=404)

    def inicio(self, erro=""):
        itens = ""
        for rid in execucoes()[:30]:
            st = status(rid)
            cls = {"rodando": "run", "concluído": "ok", "cancelado": "run"}.get(st, "err")
            urls = ""
            try:
                with open(os.path.join(BASE, rid, "urls.txt"), encoding="utf-8") as f:
                    urls = html.escape(f.read().strip().replace("\n", " · "))
            except OSError:
                pass
            itens += (f'<div class="card"><a href="/r/{rid}"><b>{rid}</b></a> '
                      f'<span class="{cls}">● {st}</span>'
                      + (f' · <a href="/relatorio/{rid}">📊 relatório</a>' if st in ("concluído", "cancelado") else "")
                      + f'<br><span class="small">{urls}</span><br>'
                      + (form_acao("cancelar", rid, "Cancelar", "Cancelar este mapeamento?",
                                   "background:#c62828;padding:6px 12px;font-size:14px") if st == "rodando" else
                         form_acao("excluir", rid, "Excluir", "Excluir este mapeamento? Não dá para desfazer.",
                                   "background:#888;padding:6px 12px;font-size:14px"))
                      + '</div>')
        aviso = f'<p class="err">{html.escape(erro)}</p>' if erro else ""
        corpo = f"""<h1>🗺️ Mapeador de jornadas</h1>{aviso}
<form method="post" action="/mapear">
<p>Cole o link da <b>seção do menu</b> (ex.: Casa, Planos de celular), um por linha:</p>
<textarea name="urls" rows="4" placeholder="https://vivo.com.br/para-voce/produtos-e-servicos/para-casa"></textarea>
<p><label><input type="checkbox" name="secao" checked style="transform:scale(1.3);margin-right:8px">
Mapear a seção inteira (todas as subpáginas do menu)</label></p>
<p><label>Máximo de páginas por seção:
<input type="number" name="max_paginas" value="40" min="1" max="200" style="width:80px;font-size:16px;padding:6px"></label></p>
<p><button type="submit">Mapear</button></p></form>
<h2>Execuções</h2>{itens or '<p class="small">Nenhuma ainda.</p>'}"""
        self.enviar(pagina("Mapeador de jornadas", corpo))

    def execucao(self, rid):
        pasta = os.path.join(BASE, rid)
        if rid not in execucoes():
            return self.enviar(pagina("404", "<p>Execução não encontrada.</p>"), codigo=404)
        st = status(rid)
        log = ""
        try:
            with open(os.path.join(pasta, "log.txt"), encoding="utf-8", errors="replace") as f:
                log = f.read()[-6000:]
        except OSError:
            pass
        linhas = ler_csv(rid)

        resumo = {}
        for l in linhas:
            k = (l["produto"], l["movimento"])
            resumo[k] = resumo.get(k, 0) + 1
        tab_resumo = "".join(f'<tr><td><span class="tag p">{html.escape(p)}</span></td>'
                             f'<td><span class="tag m">{html.escape(m)}</span></td><td>{n}</td></tr>'
                             for (p, m), n in sorted(resumo.items(), key=lambda x: -x[1]))

        cards = ""
        for l in linhas:
            jid = int(l["id"])
            prints = sorted(f for f in os.listdir(os.path.join(pasta, "prints"))
                            if f.startswith(f"j{jid:03d}_")) if os.path.isdir(os.path.join(pasta, "prints")) else []
            miniaturas = " ".join(f'<a href="/f/{rid}/prints/{f}">passo {i+1}</a>' for i, f in enumerate(prints))
            cards += f"""<div class="card"><b>#{jid} · {html.escape(l['cta'])}</b><br>
<span class="tag p">{html.escape(l['produto'])}</span><span class="tag m">{html.escape(l['movimento'])}</span>
<p class="small">{html.escape(l['card'][:220])}</p>
<p class="small">Caminho: {html.escape(l['caminho_urls'])}<br>Parou em: {html.escape(l['fim'])}</p>
<p>{miniaturas}</p></div>"""

        mermaid = ""
        mmd = os.path.join(pasta, "jornadas.mmd")
        if os.path.exists(mmd) and linhas:
            with open(mmd, encoding="utf-8") as f:
                mermaid = f"""<h2>Fluxograma</h2><div class="card" style="overflow-x:auto">
<pre class="mermaid" style="background:#fff;color:#000">{html.escape(f.read())}</pre></div>
<script type="module">import m from "https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs";m.initialize({{startOnLoad:true}});</script>"""

        botoes = ""
        if linhas:
            botoes = (f'<a class="btn" href="/relatorio/{rid}">📊 Ver relatório</a>'
                      f'<a class="btn" href="/f/{rid}/jornadas.csv">Baixar CSV</a>'
                      f'<a class="btn" href="/zip/{rid}">Baixar tudo (.zip)</a>')
        cls = {"rodando": "run", "concluído": "ok", "cancelado": "run"}.get(st, "err")
        vermelho = "background:#c62828"
        if st == "rodando":
            botoes += form_acao("cancelar", rid, "⏹ Cancelar mapeamento",
                                "Cancelar este mapeamento? O que já foi mapeado fica salvo.", vermelho)
        else:
            botoes += form_acao("excluir", rid, "🗑 Excluir",
                                "Excluir este mapeamento e todos os arquivos dele? Não dá para desfazer.", vermelho)
        corpo = f"""<p><a href="/">← voltar</a></p><h1>Execução {rid}</h1>
<p class="{cls}">● {st}{' — esta página atualiza sozinha' if st == 'rodando' else ''}</p>
<p>{len(linhas)} jornadas mapeadas</p>{botoes}
{'<h2>Resumo</h2><table><tr><th>Produto</th><th>Movimento</th><th>Qtd</th></tr>' + tab_resumo + '</table>' if tab_resumo else ''}
{mermaid}
<h2>Jornadas</h2>{cards or '<p class="small">Nenhuma ainda.</p>'}
<h2>Log</h2><pre>{html.escape(log)}</pre>
{f'<h2>Como o robô viu a página inicial</h2><img src="/f/{rid}/pagina_inicial.png">' if os.path.exists(os.path.join(pasta, "pagina_inicial.png")) else ''}"""
        # não atualiza sozinha se já terminou (para o fluxograma não ficar recarregando)
        self.enviar(pagina(f"Execução {rid}", corpo, atualizar=(st == "rodando")))

    def arquivo(self, resto):
        alvo = os.path.realpath(os.path.join(BASE, resto))
        if not alvo.startswith(os.path.realpath(BASE) + os.sep) or not os.path.isfile(alvo):
            return self.enviar(pagina("404", "<p>Arquivo não encontrado.</p>"), codigo=404)
        tipo = {".png": "image/png", ".csv": "text/csv; charset=utf-8", ".json": "application/json",
                ".mmd": "text/plain; charset=utf-8", ".txt": "text/plain; charset=utf-8"}.get(
                    os.path.splitext(alvo)[1], "application/octet-stream")
        extra = {}
        if alvo.endswith(".csv"):
            extra["Content-Disposition"] = f'attachment; filename="{quote(os.path.basename(alvo))}"'
        with open(alvo, "rb") as f:
            self.enviar(f.read(), tipo, extra=extra)

    def zipar(self, rid):
        pasta = os.path.join(BASE, rid)
        if rid not in execucoes():
            return self.enviar(pagina("404", "<p>Execução não encontrada.</p>"), codigo=404)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for raiz, _, arqs in os.walk(pasta):
                for a in arqs:
                    cheio = os.path.join(raiz, a)
                    z.write(cheio, os.path.relpath(cheio, pasta))
        self.enviar(buf.getvalue(), "application/zip",
                    extra={"Content-Disposition": f'attachment; filename="jornadas-{rid}.zip"'})

    # ------------------------------------------------------------ POST
    def do_POST(self):
        partes = self.path.strip("/").split("/")
        if len(partes) == 2 and partes[0] in ("cancelar", "excluir"):
            acao, rid = partes
            if not rid_valido(rid):
                return self.enviar(pagina("404", "<p>Execução não encontrada.</p>"), codigo=404)
            if acao == "cancelar":
                cancelar(rid)
                return self.redirecionar(f"/r/{rid}")
            excluir(rid)
            return self.redirecionar("/")
        if self.path != "/mapear":
            return self.enviar(pagina("404", "<p>Não encontrado.</p>"), codigo=404)
        tam = int(self.headers.get("Content-Length", "0") or 0)
        dados = parse_qs(self.rfile.read(min(tam, 20000)).decode("utf-8", "replace"))
        urls = [u.strip() for u in dados.get("urls", [""])[0].splitlines() if u.strip()]
        urls = [u for u in urls if u.startswith(("http://", "https://"))][:10]
        if not urls:
            return self.inicio("Cole pelo menos uma URL começando com https://")
        if alguma_rodando():
            return self.inicio("Já tem um mapeamento rodando. Espere ele terminar.")
        rid = time.strftime("%Y%m%d-%H%M%S")
        pasta = os.path.join(BASE, rid)
        os.makedirs(pasta, exist_ok=True)
        with open(os.path.join(pasta, "urls.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(urls))
        log = open(os.path.join(pasta, "log.txt"), "w", encoding="utf-8")
        try:
            max_pag = str(max(1, min(200, int(dados.get("max_paginas", ["40"])[0]))))
        except ValueError:
            max_pag = "40"
        env = dict(os.environ, SAIDA=pasta, PYTHONUNBUFFERED="1",
                   SECAO="1" if dados.get("secao") else "0", MAX_PAGINAS=max_pag)
        PROCS[rid] = subprocess.Popen([sys.executable, SCRIPT, *urls], stdout=log,
                                      stderr=subprocess.STDOUT, env=env, cwd=pasta,
                                      start_new_session=True)
        self.redirecionar(f"/r/{rid}")


if __name__ == "__main__":
    os.makedirs(BASE, exist_ok=True)
    print(f"Painel em http://0.0.0.0:{PORTA}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORTA), Handler).serve_forever()
