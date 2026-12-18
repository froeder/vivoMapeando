#!/bin/sh
# Redeploy automático do mapeador no Coolify quando há commit novo no GitHub.
# Roda no servidor pelo cron, a cada 5 minutos. Nada precisa ficar exposto na internet.
#
# Instalar:  sh /root/autodeploy-mapeador.sh instalar
# Testar:    sh /root/autodeploy-mapeador.sh

REPO_API="https://api.github.com/repos/froeder/vivoMapeando/commits/main"
CONF=/root/.mapeador-autodeploy.env
ESTADO=/root/.mapeador-ultimo-commit
SCRIPT=/root/autodeploy-mapeador.sh
LOG=/root/autodeploy-mapeador.log

ultimo_commit() {
  curl -fsS -H "Accept: application/vnd.github.sha" "$REPO_API" 2>/dev/null
}

if [ "$1" = "instalar" ]; then
  if [ ! -f "$CONF" ]; then
    cat > "$CONF" <<'EOF'
# Cole entre as aspas (Coolify > app > Webhooks > Deploy Webhook)
WEBHOOK=""
# Cole entre as aspas (Coolify > Keys & Tokens > API tokens, permissão "deploy")
TOKEN=""
EOF
    chmod 600 "$CONF"
  fi
  ultimo_commit > "$ESTADO"
  ( crontab -l 2>/dev/null | grep -v autodeploy-mapeador; \
    echo "*/5 * * * * sh $SCRIPT >> $LOG 2>&1" ) | crontab -
  echo "Instalado. Agora edite o arquivo de configuração:"
  echo "  nano $CONF"
  exit 0
fi

. "$CONF"
if [ -z "$WEBHOOK" ] || [ -z "$TOKEN" ]; then
  echo "$(date '+%F %T') falta WEBHOOK ou TOKEN em $CONF"
  exit 1
fi

ATUAL=$(ultimo_commit)
[ -n "$ATUAL" ] || { echo "$(date '+%F %T') não consegui ler o GitHub"; exit 0; }
[ "$ATUAL" = "$(cat "$ESTADO" 2>/dev/null)" ] && exit 0

echo "$(date '+%F %T') commit novo $ATUAL, pedindo redeploy"
if curl -fsS -H "Authorization: Bearer $TOKEN" "$WEBHOOK"; then
  echo "$ATUAL" > "$ESTADO"
  echo
else
  echo "$(date '+%F %T') o Coolify recusou o redeploy (confira WEBHOOK e TOKEN)"
fi
