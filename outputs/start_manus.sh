#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/.."
if ! systemctl --user is-active --quiet manus-right.service; then
    systemd-run --user --unit=manus-right --collect --property=KillSignal=SIGINT "$PWD/.venv/bin/python" -I "$PWD/outputs/glove.py"
fi
for i in {1..30}; do
    if curl -fs http://127.0.0.1:8756/frame >/dev/null; then
        echo "http://127.0.0.1:8756/"
        exec systemd-run --user --collect --quiet xdg-open http://127.0.0.1:8756/
    fi
    sleep .5
done
echo "MANUS 服务未就绪，请检查接收器及是否有其他 MANUS 程序占用。"
exit 1
