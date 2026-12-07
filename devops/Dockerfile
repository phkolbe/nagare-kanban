# Imagem nagare-devops (NGK-141, F1b DevOps): a CLI devops/nagare.py, o ponto de entrada
# das ações (devops/nagare_ci.py) e o nagare-relay. Só a biblioteca padrão do Python e o
# git (para --cards auto e event git). Montada pelo workflow devops-imagem.yml na tag
# devops-vX.Y.Z → ghcr.io/phkolbe/nagare-devops:X.Y.Z.
#
#   docker build -t nagare-devops devops
#   docker run --rm -e NAGARE_COMMAND=deploy -e NAGARE_ENV=hml … nagare-devops   (pipe)
#   docker run --rm … nagare-devops readiness NGK-1 NGK-2                         (CLI)
#   docker run -d --user 10001 -v relay:/data -p 8787:8787 … nagare-devops relay run
FROM python:3.13-alpine

LABEL org.opencontainers.image.title="nagare-devops" \
      org.opencontainers.image.description="CLI, ações de CI e nagare-relay do Nagare Kanban" \
      org.opencontainers.image.source="https://github.com/phkolbe/nagare-kanban"

# O clone do CI pertence a outro usuário: sem o safe.directory o git recusa ler.
RUN apk add --no-cache git ca-certificates \
    && git config --system --add safe.directory '*' \
    && adduser -D -H -u 10001 nagare \
    && mkdir -p /data /opt/nagare/relay \
    && chown nagare /data

COPY nagare.py nagare_ci.py /opt/nagare/
COPY relay/nagare_relay.py /opt/nagare/relay/

RUN printf '#!/bin/sh\nexec python /opt/nagare/nagare.py "$@"\n' > /usr/local/bin/nagare \
    && printf '#!/bin/sh\nexec python /opt/nagare/nagare_ci.py "$@"\n' > /usr/local/bin/nagare-devops \
    && printf '#!/bin/sh\nexec python /opt/nagare/relay/nagare_relay.py "$@"\n' > /usr/local/bin/nagare-relay \
    && chmod 0755 /usr/local/bin/nagare /usr/local/bin/nagare-devops /usr/local/bin/nagare-relay \
    && python -m compileall -q /opt/nagare

ENV PYTHONUNBUFFERED=1 \
    RELAY_DATA=/data \
    RELAY_LISTEN=0.0.0.0:8787

EXPOSE 8787
# Sem argumentos: o modo das ações (lê NAGARE_COMMAND). "relay …" roda o relay; o resto
# vai direto para a CLI.
ENTRYPOINT ["nagare-devops"]
