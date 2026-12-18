# Mapeador de jornadas

Painel web que mapeia automaticamente as jornadas de contratação de um site.
Você informa o link de uma seção do menu (ex.: Casa, Planos de celular); o mapeador
descobre as subpáginas pelo menu do site (ou, se não der, pelos links dentro do mesmo
caminho) e, em cada card com botão de contratar/consultar, clica, segue o fluxo e classifica:

- **Produto:** pré, controle, pós, fibra, TV, fixo ou combo (ex.: fibra + pós)
- **Movimento:** alta, portabilidade, migração ou troca de aparelho

O mapeador nunca preenche dados pessoais e nunca clica em finalizar/pagar:
ele para no primeiro formulário obrigatório.

## Arquivos

| Arquivo | O que faz |
|---|---|
| `mapear_jornadas.py` | Navega pelo site com Playwright e gera os resultados |
| `app.py` | Painel web (porta 8000) para iniciar mapeamentos e ver resultados |
| `Dockerfile` | Imagem com Python, Playwright e Chromium |

## Deploy no Coolify

1. **+ New → Public/Private Repository** e escolha este repositório (build pack: **Dockerfile**).
2. **Domains:** vazio (o painel não tem senha; acesse só pelo Tailscale).
3. **Ports Exposes:** `8000` · **Ports Mappings:** `8095:8000`
4. **Persistent Storage:** volume com destino `/app/saida`.
5. **Deploy** e acesse `http://IP-DO-SERVIDOR:8095`.

## Resultados de cada execução

- `jornadas.csv`: uma linha por card (separador `;`)
- `jornadas.json`: todos os passos em detalhe
- `jornadas.mmd`: fluxograma Mermaid (aparece desenhado no painel)
- `prints/`: print de cada passo

## Ajustes

Variáveis de ambiente (configuráveis no Coolify):

- `MAX_PASSOS` (padrão 8): quantos passos seguir por jornada
- `PAUSA_SEG` (padrão 2): pausa entre cliques
- `MAX_CTAS` (padrão 200): limite de cards por página
- `MAX_PAGINAS` (padrão 40): limite de subpáginas por seção (também ajustável no painel)
- A jornada termina quando o clique sai do domínio do site (entrada na loja); o destino vai na coluna `destino`
- `PREENCHER_CEP=1` (desligado por padrão): preenche CEP/número de teste (`CEP_TESTE`, `NUMERO_TESTE`)

As palavras-chave da classificação ficam em `PRODUTOS` e `MOVIMENTOS`,
no topo de `mapear_jornadas.py`. Ajuste se o site usar outros termos.

## Rodar sem o painel

    docker build -t mapeador-jornadas .
    docker run --rm --shm-size=1g -v "$PWD/saida:/app/saida" \
      --entrypoint python mapeador-jornadas mapear_jornadas.py https://www.site.com.br/planos
