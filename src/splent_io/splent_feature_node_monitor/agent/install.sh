#!/bin/sh
# Install or update spark-agent on this machine (run as root):
#   sudo sh install.sh <node number> <portal telemetry URL>
# The token is read from standard input, so it never ends up in the shell
# history or in ps:  sudo sh install.sh 1 https://.../machines/api/telemetry < token.txt
set -eu
here=$(dirname "$0")
node=${1:?node number}
url=${2:?telemetry URL}
install -d -m 755 /opt/spark-agent
install -m 644 "$here/spark_agent.py" /opt/spark-agent/spark_agent.py
install -m 644 "$here/spark-agent.service" /etc/systemd/system/spark-agent.service
if [ ! -t 0 ]; then
  IFS= read -r token || true
  umask 077
  printf 'SPARK_AGENT_NODE=%s\nSPARK_AGENT_URL=%s\nSPARK_AGENT_TOKEN=%s\n' "$node" "$url" "$token" > /etc/spark-agent.env
fi
chmod 600 /etc/spark-agent.env
systemctl daemon-reload
systemctl enable --now spark-agent
systemctl restart spark-agent
systemctl --no-pager --lines=3 status spark-agent
