"""
Mapeador de jornadas a partir dos cards de "Contratar".

Para cada card/CTA de contratação encontrado nas páginas iniciais:
  1. abre uma sessão limpa do navegador
  2. guarda o texto do card (nome do plano, preço, benefícios)
  3. clica e segue o fluxo pelos botões "Continuar / Próximo / Avançar"
  4. registra cada passo (URL, título, campos do formulário, print)
  5. classifica a jornada: produto (pré, controle, pós, fibra, TV, combo)
     e movimento (alta, portabilidade, migração, troca de aparelho)

O script NUNCA preenche dados pessoais e NUNCA clica em botões de
finalizar/pagar: ele para quando o formulário exige dados ou chega no fim.

Uso:
  python mapear_jornadas.py https://www.site.com.br/ https://www.site.com.br/planos
Saída (pasta ./saida):
  jornadas.json, jornadas.csv, jornadas.mmd (fluxograma Mermaid), prints/
"""

import asyncio
import csv
import json
import os
import re
import sys
import time
from urllib.parse import urljoin, urlparse

from playwright.async_api import async_playwright

# ---------------------------------------------------------------- ajustes
SAIDA = os.environ.get("SAIDA", "saida")
MAX_PASSOS = int(os.environ.get("MAX_PASSOS", "8"))
PAUSA_SEG = float(os.environ.get("PAUSA_SEG", "2"))      # pausa entre ações (seja educado com o site)
MAX_CTAS = int(os.environ.get("MAX_CTAS", "200"))
PREENCHER_CEP = os.environ.get("PREENCHER_CEP", "0") == "1"   # desligado: a jornada termina ao entrar na loja
SECAO = os.environ.get("SECAO", "1") != "0"                 # 1 = mapear a seção inteira a partir do link
MAX_PAGINAS = int(os.environ.get("MAX_PAGINAS", "40"))     # limite de subpáginas por seção
HEADLESS = os.environ.get("HEADLESS", "1") != "0"
# endereço público de teste, para jornadas que pedem CEP (ex.: consultar disponibilidade de fibra)
CEP_TESTE = os.environ.get("CEP_TESTE", "01310-100")      # Av. Paulista, São Paulo
NUMERO_TESTE = os.environ.get("NUMERO_TESTE", "1000")
# palavras extras de botão, separadas por vírgula (ex.: "saiba mais,ver detalhes")
CTA_EXTRA = [w.strip() for w in os.environ.get("CTA_EXTRA", "").split(",") if w.strip()]

# elementos clicáveis: links, botões e divs/spans que funcionam como botão
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
SELETOR = "a, button, [role=button], [role=link], input[type=button], input[type=submit], [onclick]"

_CTA = (r"contratar|contrate|assinar|assine|quero|eu quero|comprar|compre|aproveitar|aproveite|escolher|escolha|pedir|pe[cç]a j[aá]"
        r"|consultar|consulte|verificar|verifique|confira|conferir|ver disponibilidade|ver planos|ver ofertas|simular|simule")
CTA_RE = re.compile(r"\b(" + "|".join([_CTA] + [re.escape(w) for w in CTA_EXTRA]) + r")\b", re.I)
PROXIMO_RE = re.compile(r"\b(continuar|pr[oó]ximo|avan[cç]ar|seguir|prosseguir|ir para|confirmar plano|escolher este|consultar|verificar|buscar|pesquisar|ver planos|ver ofertas)\b", re.I)
# botões de informação, que não começam uma jornada
IGNORAR_RE = re.compile(r"mais informa|detalhes|regulamento|baixar|condi[cç][oõ]es|\bapps?\b|whats\s?app|saiba mais|termos|compartilhar|voltar|fechar", re.I)
PARAR_RE = re.compile(r"\b(finalizar|pagar|concluir|confirmar pedido|confirmar compra|enviar pedido|assinar contrato)\b", re.I)

PRODUTOS = {
    "fibra":    r"\bfibra\b|banda larga|internet (residencial|em casa|fixa)|\b\d{2,4}\s?mega\b",  # GB/giga = franquia de celular
    "pos":      r"p[oó]s[\s-]?pago|\bp[oó]s\b",
    "controle": r"\bcontrole\b",
    "pre":      r"pr[eé][\s-]?pago|\bpr[eé]\b|recarga",
    "tv":       r"\btv\b|televis[aã]o|canais",
    "fixo":     r"telefone fixo|\bfixo\b",
}
MOVIMENTOS = {
    "portabilidade": r"portabilidade|trazer (o |seu |meu )?n[uú]mero|traga seu n[uú]mero|manter (o |seu )?n[uú]mero|outra operadora",
    "migracao":      r"migra[cç][aã]o|migrar|mudar (de |o )?plano|trocar (de |o )?plano|j[aá] (sou|é) cliente|upgrade",
    "troca":         r"troca de aparelho|trocar (de )?(celular|aparelho)|novo (celular|aparelho|smartphone)|comprar (celular|aparelho)",
    "alta":          r"novo n[uú]mero|n[uú]mero novo|nova linha|novo chip|chip novo|ainda n[aã]o (sou|é) cliente",
}


def classificar(texto: str) -> dict:
    t = texto.lower()
    produtos = [p for p, rx in PRODUTOS.items() if re.search(rx, t)]
    # "controle" e "pré" costumam aparecer como menção em páginas de pós; prioriza o mais específico
    if "pos" in produtos and "controle" in produtos and re.search(r"\bcontrole\b", t[:400]) is None:
        produtos.remove("controle")
    movimentos = [m for m, rx in MOVIMENTOS.items() if re.search(rx, t)]
    if not movimentos:
        movimentos = ["alta (presumida)"]
    tipo_produto = " + ".join(produtos) if produtos else "indefinido"
    if len(produtos) > 1:
        tipo_produto = "combo: " + tipo_produto
    return {"produto": tipo_produto, "movimento": " / ".join(movimentos)}


JS_TEXTO_CARD = """
(el) => {
  // sobe na árvore até achar um bloco com preço (o "card")
  let n = el;
  for (let i = 0; i < 8 && n; i++) {
    const t = (n.innerText || '').trim();
    if (/R\\$\\s?\\d/.test(t) && t.length < 2000) return t;
    n = n.parentElement;
  }
  return (el.closest('section,article,li,div')?.innerText || el.innerText || '').slice(0, 1500);
}
"""

JS_PARECE_BOTAO = """
(el) => {
  if (el.tagName === 'BUTTON' || el.getAttribute('role') === 'button') return true;
  const cls = (el.className && el.className.toString ? el.className.toString() : '').toLowerCase();
  if (/btn|button|cta|botao/.test(cls)) return true;
  const st = getComputedStyle(el);
  const fundo = st.backgroundColor;
  return fundo && fundo !== 'rgba(0, 0, 0, 0)' && fundo !== 'transparent';  // link com cara de botão
}
"""

JS_CAMPOS = """
() => Array.from(document.querySelectorAll('input,select,textarea'))
  .filter(e => e.offsetParent !== null && e.type !== 'hidden')
  .map(e => {
    const lab = e.labels && e.labels[0] ? e.labels[0].innerText : '';
    return (lab || e.placeholder || e.name || e.id || e.type || '').trim().slice(0, 60)
      + (e.required ? '*' : '');
  })
"""


async def fechar_banner_cookies(page):
    # recusa/fecha banners de cookie de forma conservadora (prefere "rejeitar")
    for rx in [r"rejeitar|recusar|somente (os )?necess[aá]rios", r"fechar|entendi|ok"]:
        try:
            btn = page.get_by_role("button", name=re.compile(rx, re.I)).first
            if await btn.is_visible(timeout=1000):
                await btn.click(timeout=2000)
                return
        except Exception:
            pass


async def preencher_endereco(page):
    """Preenche só campos de CEP e número com um endereço público de teste. Nunca dados pessoais."""
    preencheu = False
    campos = page.locator("input:visible")
    for i in range(await campos.count()):
        c = campos.nth(i)
        try:
            if (await c.input_value()).strip():
                continue
            rotulo = " ".join(filter(None, [
                await c.get_attribute("name"), await c.get_attribute("id"),
                await c.get_attribute("placeholder"), await c.get_attribute("aria-label"),
                await c.evaluate("e => e.labels && e.labels[0] ? e.labels[0].innerText : ''")])).lower()
            if re.search(r"\bcep\b|zip|postal", rotulo):
                await c.fill(CEP_TESTE)
                preencheu = True
            elif re.search(r"\bn[uú]mero\b|\bnum\b|^n[º°o]?$|number", rotulo) and not re.search(r"celular|telefone|tel|cpf|cart", rotulo):
                await c.fill(NUMERO_TESTE)
                preencheu = True
        except Exception:
            pass
    if preencheu:
        await page.wait_for_timeout(1500)  # deixa o site buscar o endereço
    return preencheu


async def listar_ctas(page):
    ctas, vistos = [], set()
    els = page.locator(SELETOR)
    total = await els.count()
    for i in range(total):
        el = els.nth(i)
        try:
            if not await el.is_visible():
                continue
            txt = (await el.inner_text()).strip()
        except Exception:
            continue
        if not txt or len(txt) > 60 or IGNORAR_RE.search(txt):
            continue
        card = await el.evaluate(JS_TEXTO_CARD)
        # regra 1: o botão tem uma palavra de ação conhecida (consultar, contratar, assine...)
        # regra 2: é um botão "de verdade" dentro de um card com preço, mesmo com outra palavra
        por_palavra = bool(CTA_RE.search(txt))
        por_card = (re.search(r"R\$\s?\d", card) is not None) and await el.evaluate(JS_PARECE_BOTAO)
        if not (por_palavra or por_card):
            continue
        href = await el.get_attribute("href") or ""
        chave = (txt.lower(), href, card[:120])
        if chave in vistos:
            continue
        vistos.add(chave)
        ctas.append({"indice_dom": i, "texto_cta": txt, "href": href, "texto_card": card})
    return ctas


async def registrar_passo(page, jid, n):
    os.makedirs(f"{SAIDA}/prints", exist_ok=True)
    arq = f"{SAIDA}/prints/j{jid:03d}_p{n:02d}.png"
    try:
        await page.screenshot(path=arq, full_page=True, timeout=15000)
    except Exception:
        arq = ""
    h1 = ""
    try:
        h1 = (await page.locator("h1").first.inner_text(timeout=1500)).strip()
    except Exception:
        pass
    campos = []
    try:
        campos = await page.evaluate(JS_CAMPOS)
    except Exception:
        pass
    texto = ""
    try:
        texto = (await page.locator("body").inner_text(timeout=3000))[:3000]
    except Exception:
        pass
    return {"passo": n, "url": page.url, "titulo": await page.title(), "h1": h1,
            "campos": campos, "print": arq, "_texto": texto}


async def achar_proximo(page):
    botoes = page.locator(SELETOR)
    for i in range(await botoes.count()):
        b = botoes.nth(i)
        try:
            if not await b.is_visible() or not await b.is_enabled():
                continue
            txt = (await b.inner_text()).strip() or (await b.get_attribute("value") or "")
        except Exception:
            continue
        if PARAR_RE.search(txt):
            continue
        if PROXIMO_RE.search(txt) or CTA_RE.search(txt):
            return b, txt
    return None, ""


async def seguir_jornada(browser, url_inicio, cta, jid):
    ctx = await browser.new_context(locale="pt-BR", viewport={"width": 1366, "height": 900},
                                    user_agent=UA)
    page = await ctx.new_page()
    passos, motivo_fim, destino = [], "", ""
    try:
        await page.goto(url_inicio, wait_until="domcontentloaded", timeout=45000)
        await page.wait_for_timeout(PAUSA_SEG * 1000)
        await fechar_banner_cookies(page)
        await rolar(page)
        el = page.locator(SELETOR).nth(cta["indice_dom"])

        # o clique pode abrir nova aba
        try:
            async with ctx.expect_page(timeout=4000) as nova:
                await el.click(timeout=8000)
            page = await nova.value
        except Exception:
            pass
        await page.wait_for_load_state("domcontentloaded")
        await page.wait_for_timeout(PAUSA_SEG * 1000)

        host_inicio = urlparse(url_inicio).netloc.lower().removeprefix("www.")
        for n in range(1, MAX_PASSOS + 1):
            if PREENCHER_CEP:
                await preencher_endereco(page)
            passo = await registrar_passo(page, jid, n)
            passos.append(passo)
            host_atual = urlparse(page.url).netloc.lower().removeprefix("www.")
            if host_atual and host_atual != host_inicio:
                # saiu do site institucional: daqui pra frente é a loja, a jornada está definida
                destino = page.url
                motivo_fim = f"entrou na loja ({host_atual})"
                break
            obrigatorios = [c for c in passo["campos"] if c.endswith("*")
                            and not re.search(r"cep|n[uú]mero|complemento", c, re.I)]
            if obrigatorios:
                motivo_fim = "formulário pede dados (não preenchido)"
                break
            btn, txt = await achar_proximo(page)
            if not btn:
                motivo_fim = "sem botão de avançar"
                break
            antes = (page.url, passo["_texto"][:500])
            await btn.click(timeout=8000)
            await page.wait_for_timeout(PAUSA_SEG * 1000)
            depois_txt = ""
            try:
                depois_txt = (await page.locator("body").inner_text(timeout=3000))[:500]
            except Exception:
                pass
            if (page.url, depois_txt) == antes:
                motivo_fim = f"clique em '{txt}' não mudou a página"
                break
        else:
            motivo_fim = "limite de passos"
    except Exception as e:
        motivo_fim = f"erro: {type(e).__name__}: {str(e)[:120]}"
    finally:
        await ctx.close()

    texto_total = " ".join([cta["texto_cta"], cta["texto_card"], cta["href"]] +
                           [p["url"] + " " + p["titulo"] + " " + p["h1"] + " " + p["_texto"] for p in passos])
    # o card pesa mais na classificação de produto; o fluxo pesa no movimento
    cls_card = classificar(cta["texto_card"] + " " + cta["texto_cta"] + " " +
                           urlparse(url_inicio).path.replace("-", " ").replace("/", " "))
    cls_fluxo = classificar(texto_total)
    urls_fluxo = " ".join([cta["href"]] + [p["url"] for p in passos]).lower()
    if re.search(r"[?&/=_.-]alta\b|novalinha|nova-linha|linha-nova", urls_fluxo) and "alta" not in cls_fluxo["movimento"].split(" / "):
        cls_fluxo["movimento"] = " / ".join([m for m in cls_fluxo["movimento"].split(" / ") if m != "alta (presumida)"] + ["alta"])
    produto = cls_card["produto"] if cls_card["produto"] != "indefinido" else cls_fluxo["produto"]
    for p in passos:
        p.pop("_texto", None)
    return {
        "id": jid, "pagina_inicial": url_inicio, "cta": cta["texto_cta"],
        "card": re.sub(r"\s+", " ", cta["texto_card"])[:300],
        "produto": produto, "movimento": cls_fluxo["movimento"],
        "num_passos": len(passos), "fim": motivo_fim, "passos": passos,
        "destino": destino or (passos[-1]["url"] if passos else ""),
        "entrou_loja": bool(destino),
    }


def salvar(jornadas):
    os.makedirs(SAIDA, exist_ok=True)
    with open(f"{SAIDA}/jornadas.json", "w", encoding="utf-8") as f:
        json.dump(jornadas, f, ensure_ascii=False, indent=2)

    with open(f"{SAIDA}/jornadas.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["id", "pagina_inicial", "cta", "produto", "movimento", "num_passos",
                    "fim", "destino", "card", "caminho_urls"])
        for j in jornadas:
            caminho = " > ".join(urlparse(p["url"]).path or "/" for p in j["passos"])
            w.writerow([j["id"], j["pagina_inicial"], j["cta"], j["produto"], j["movimento"],
                        j["num_passos"], j["fim"], j.get("destino", ""), j["card"], caminho])

    # fluxograma: produto -> passos (URLs compartilhadas viram o mesmo nó)
    nos, linhas = {}, ["flowchart LR"]
    def no(rotulo):
        if rotulo not in nos:
            nos[rotulo] = f"n{len(nos)}"
            seguro = rotulo.replace('"', "'")[:60]
            linhas.append(f'  {nos[rotulo]}["{seguro}"]')
        return nos[rotulo]
    arestas = set()
    for j in jornadas:
        anterior = no(f"{j['produto']} | {j['movimento']}")
        for p in j["passos"]:
            atual = no(urlparse(p["url"]).path or "/")
            if (anterior, atual) not in arestas and anterior != atual:
                arestas.add((anterior, atual))
                linhas.append(f"  {anterior} --> {atual}")
            anterior = atual
    with open(f"{SAIDA}/jornadas.mmd", "w", encoding="utf-8") as f:
        f.write("\n".join(linhas) + "\n")


JS_LINKS_MENU = r"""
(alvo) => {
  const norm = h => { try { const u = new URL(h, location.href);
      return (u.host.replace(/^www\./, '') + u.pathname.replace(/\/+$/, '')).toLowerCase(); } catch (e) { return ''; } };
  const alvoN = norm(alvo);
  const zonas = document.querySelectorAll(
    'header, nav, [role=navigation], [role=menu], [role=menubar], [class*=menu i], [class*=nav i]');
  const links = new Set();
  zonas.forEach(z => z.querySelectorAll('a[href]').forEach(a => links.add(a)));
  const item = a => ({ href: (a.href || '').split('#')[0],
                       texto: (a.innerText || a.getAttribute('aria-label') || a.title || '').trim() });
  // 1. links do menu que ficam "abaixo" do link enviado (mesmo caminho)
  const abaixo = [...links].filter(a => norm(a.href).startsWith(alvoN + '/')).map(item);
  // 2. o menor bloco do menu em volta do item: só os vizinhos imediatos, nunca o menu inteiro
  const grupo = [];
  links.forEach(a => {
    if (norm(a.href) !== alvoN) return;
    let n = a.parentElement;
    for (let i = 0; i < 5 && n; i++, n = n.parentElement) {
      const qtd = n.querySelectorAll('a[href]').length;
      if (qtd >= 2) { if (qtd <= 25) n.querySelectorAll('a[href]').forEach(x => grupo.push(item(x))); break; }
    }
  });
  return { abaixo, grupo };
}
"""


def _normalizar(u, base_url, host):
    try:
        p = urlparse(urljoin(base_url, u))
    except Exception:
        return None
    if p.scheme not in ("http", "https") or p.netloc.lower().removeprefix("www.") != host:
        return None
    caminho = re.sub(r"/+$", "", p.path) or "/"
    if re.search(r"\.(pdf|jpe?g|png|gif|svg|webp|zip|docx?|xlsx?|mp4)$", caminho, re.I):
        return None
    if re.search(r"regulamento|termos|politica|privacidade|/ajuda", caminho, re.I):
        return None  # páginas só informativas, sem jornada
    return f"{p.scheme}://{p.netloc}{caminho}"


async def abrir(page, url):
    await page.goto(url, wait_until="domcontentloaded", timeout=45000)
    try:
        await page.wait_for_load_state("networkidle", timeout=15000)
    except Exception:
        pass
    await page.wait_for_timeout(PAUSA_SEG * 1000)
    await fechar_banner_cookies(page)


async def rolar(page):
    # rola a página para carregar cards preguiçosos (lazy load)
    for _ in range(8):
        await page.mouse.wheel(0, 1500)
        await page.wait_for_timeout(400)


async def descobrir_paginas(browser, url_secao):
    """Subpáginas de uma seção. Regra principal: só páginas dentro do caminho do link enviado
    (ex.: .../para-casa/...), achadas no menu e nos links das páginas. O bloco do menu em volta
    do item só é usado se essa regra não achar nada."""
    b = urlparse(url_secao)
    host = b.netloc.lower().removeprefix("www.")
    inicio = _normalizar(url_secao, url_secao, host) or url_secao
    prefixo = urlparse(inicio).path
    dentro = lambda u: prefixo == "/" or urlparse(u).path == prefixo or urlparse(u).path.startswith(prefixo + "/")
    paginas, origem = [inicio], {inicio: "link enviado"}

    def adicionar(href, base, rotulo, exigir_caminho=True):
        n = _normalizar(href, base, host)
        if n and n not in origem and (dentro(n) or not exigir_caminho):
            origem[n] = rotulo
            paginas.append(n)
            return n
        return None

    ctx = await browser.new_context(locale="pt-BR", user_agent=UA, viewport={"width": 1366, "height": 900})
    page = await ctx.new_page()
    try:
        await abrir(page, inicio)
        try:
            menu = await page.evaluate(JS_LINKS_MENU, inicio)
        except Exception:
            menu = {"abaixo": [], "grupo": []}

        # 1) menu: itens dentro do caminho da seção
        for it in menu["abaixo"]:
            adicionar(it["href"], inicio, f"menu: {it['texto'][:40]}")
        print(f"    Menu: {len(paginas) - 1} subpáginas dentro de {prefixo}")

        # 2) links das páginas dentro do mesmo caminho (navega até MAX_PAGINAS páginas)
        fila, visitadas = [inicio] + paginas[1:], set()
        while fila and len(visitadas) < MAX_PAGINAS:
            url = fila.pop(0)
            if url in visitadas:
                continue
            visitadas.add(url)
            print(f"    Procurando links em {urlparse(url).path} ({len(visitadas)}/{MAX_PAGINAS})", flush=True)
            if url != inicio:
                try:
                    await abrir(page, url)
                except Exception:
                    continue
            try:
                hrefs = await page.locator("a[href]").evaluate_all("els => els.map(e => e.href)")
            except Exception:
                hrefs = []
            for h in hrefs:
                n = adicionar(h, url, "link na página")
                if n:
                    fila.append(n)
        print(f"    Total dentro de {prefixo}: {len(paginas) - 1} subpáginas")

        # 3) plano B: se nada estiver dentro do caminho, usa só o bloco imediato do menu
        if len(paginas) == 1 and menu["grupo"]:
            for it in menu["grupo"]:
                adicionar(it["href"], inicio, f"bloco do menu: {it['texto'][:40]}", exigir_caminho=False)
            print(f"    Nenhuma subpágina no caminho; usando o bloco do menu: {len(paginas) - 1} páginas")
    finally:
        await ctx.close()

    if len(paginas) > MAX_PAGINAS:
        print(f"    Limitando a {MAX_PAGINAS} páginas (ajuste MAX_PAGINAS se quiser mais)")
    return [(u, origem[u]) for u in paginas[:MAX_PAGINAS]]


async def mapear_pagina(browser, url, jornadas, vistos, jid, primeira):
    ctx = await browser.new_context(locale="pt-BR", user_agent=UA, viewport={"width": 1366, "height": 900})
    page = await ctx.new_page()
    ctas = []
    try:
        await abrir(page, url)
        print(f"    Título: {await page.title()!r}")
        os.makedirs(f"{SAIDA}/prints", exist_ok=True)
        if primeira:
            try:
                await page.screenshot(path=f"{SAIDA}/pagina_inicial.png")
            except Exception:
                pass
        await rolar(page)
        ctas = (await listar_ctas(page))[:MAX_CTAS]
        if not ctas:
            try:
                textos = await page.locator(SELETOR).evaluate_all(
                    "els => [...new Set(els.map(e => (e.innerText||e.value||'').trim()).filter(t => t && t.length < 40))]")
                print("    Nenhum botão reconhecido. Textos de botões/links: " + " | ".join(textos[:60]))
            except Exception:
                pass
    except Exception as e:
        print(f"    erro ao abrir: {type(e).__name__}: {str(e)[:100]}")
    finally:
        await ctx.close()

    novos = []
    for cta in ctas:
        # a mesma oferta costuma aparecer em várias páginas da seção: mapeia uma vez só
        chave = (cta["texto_cta"].lower(), re.sub(r"\s+", " ", cta["texto_card"])[:150].lower())
        if chave in vistos:
            jornadas[vistos[chave]]["tambem_em"].append(url)
            continue
        novos.append((cta, chave))
    print(f"    {len(ctas)} botões de jornada ({len(novos)} novos, {len(ctas) - len(novos)} repetidos de outras páginas)")

    for cta, chave in novos:
        jid += 1
        t0 = time.time()
        j = await seguir_jornada(browser, url, cta, jid)
        j["tambem_em"] = []
        vistos[chave] = len(jornadas)
        jornadas.append(j)
        print(f"    #{jid:03d} [{j['produto']} | {j['movimento']}] "
              f"{j['num_passos']} passos – {j['fim']} ({time.time()-t0:.0f}s)")
        salvar(jornadas)  # salva a cada jornada, para não perder nada se cair
    return jid, len(ctas), len(novos)


async def main(urls):
    jornadas, vistos, jid, paginas_info = [], {}, 0, []
    os.makedirs(SAIDA, exist_ok=True)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=HEADLESS, args=["--no-sandbox"])
        for url in urls:
            if SECAO:
                print(f"[+] Descobrindo subpáginas da seção {url}")
                paginas = await descobrir_paginas(browser, url)
            else:
                paginas = [(url, "link enviado")]
            print(f"    {len(paginas)} páginas para mapear:")
            for u, o in paginas:
                print(f"      - {urlparse(u).path}  ({o})")
            for i, (u, origem) in enumerate(paginas, 1):
                print(f"[+] Página {i}/{len(paginas)}: {u}")
                jid, n_ctas, n_novos = await mapear_pagina(browser, u, jornadas, vistos, jid,
                                                           primeira=(not paginas_info))
                paginas_info.append({"secao": url, "url": u, "origem": origem,
                                     "botoes": n_ctas, "jornadas_novas": n_novos})
                with open(f"{SAIDA}/paginas.json", "w", encoding="utf-8") as f:
                    json.dump(paginas_info, f, ensure_ascii=False, indent=2)
                salvar(jornadas)
        await browser.close()
    salvar(jornadas)
    print(f"[ok] {len(paginas_info)} páginas, {len(jornadas)} jornadas salvas em {SAIDA}/")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    asyncio.run(main(sys.argv[1:]))
