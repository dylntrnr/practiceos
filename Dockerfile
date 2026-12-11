# practiceOS in a container. Two users, and neither is root:
#   pos        runs the web app and the scheduler, and owns the home (/data/home, a named volume)
#   pos-agent  runs every command the agent can influence (config.json "agent_user", set by `pos isolate`).
#              It shares the group `pos`, so it can work in the home, but it cannot write records/server/
#              (stages, approvals, grades, logins), so it cannot approve its own work or let itself in.
# The server switches to pos-agent with `setpriv` (practiceos/tools.py). For that, /usr/local/bin/setpriv
# carries the setuid/setgid file capabilities and only the group `pos-setpriv`, whose one member is `pos`, may
# run it. pos-agent is not in that group. docker-compose.yml also drops every other capability.
# Build from the repo root:  docker build -t practiceos:local .
FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends git openssl ca-certificates tzdata libcap2-bin \
 && groupadd --system pos \
 && groupadd --system pos-setpriv \
 && useradd --system --gid pos --groups pos-setpriv --home-dir /data/home --no-create-home \
      --shell /usr/sbin/nologin pos \
 && groupadd --system pos-agent \
 && useradd --system --gid pos-agent --groups pos --home-dir /nonexistent --no-create-home \
      --shell /usr/sbin/nologin pos-agent \
 && install -o root -g pos-setpriv -m 0750 /usr/bin/setpriv /usr/local/bin/setpriv \
 && setcap cap_setuid,cap_setgid+ep /usr/local/bin/setpriv \
 && apt-get purge -y libcap2-bin && apt-get autoremove -y \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/practiceos
COPY pyproject.toml README.md LICENSE ./
COPY practiceos ./practiceos
RUN pip install --no-cache-dir . && cd / && rm -rf /opt/practiceos

# The named volumes copy these folders, with their owner and mode, the first time they are mounted.
RUN mkdir -p /data/home /data/backups \
 && chown pos:pos /data/home /data/backups \
 && chmod 2770 /data/home && chmod 700 /data/backups

ENV POS_HOME=/data/home \
    POS_BACKUPS=/data/backups \
    PYTHONUNBUFFERED=1

USER pos
WORKDIR /data/home
EXPOSE 8740
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python3 -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8740/healthz', timeout=4)" || exit 1
CMD ["pos", "serve", "8740", "--host", "0.0.0.0"]
