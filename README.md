# Mapeador de jornadas

Painel web que mapeia automaticamente as jornadas de contratação de um site.
Para cada card de "Contratar", o mapeador clica, segue o fluxo e classifica:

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

As palavras-chave da classificação ficam em `PRODUTOS` e `MOVIMENTOS`,
no topo de `mapear_jornadas.py`. Ajuste se o site usar outros termos.

## Rodar sem o painel

    docker build -t mapeador-jornadas .
    docker run --rm --shm-size=1g -v "$PWD/saida:/app/saida" \
      --entrypoint python mapeador-jornadas mapear_jornadas.py https://www.site.com.br/planos

## Redeploy automático

O Coolify fica só no Tailscale, então o GitHub não consegue avisá-lo a cada push. O `autodeploy.sh` roda no servidor pelo cron, confere o GitHub a cada 5 minutos e chama o Deploy Webhook do Coolify quando há commit novo.

    curl -fsSL https://raw.githubusercontent.com/froeder/vivoMapeando/main/autodeploy.sh -o /root/autodeploy-mapeador.sh
    sh /root/autodeploy-mapeador.sh instalar
    nano /root/.mapeador-autodeploy.env   # cole WEBHOOK e TOKEN

Log em `/root/autodeploy-mapeador.log`.
