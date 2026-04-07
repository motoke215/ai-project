"""
restart_api.py — OpenClaw 远程重启 API
独立于 Gateway 运行，网关挂了也能响应。

用法：
    python restart_api.py [--port 5000]

API 端点：
    GET /health                          — 健康检查（无需 token）
    GET /restart/openclaw?token=<token>  — 重启 OpenClaw Gateway
    GET /restart/bridge?token=<token>    — 重启 Telegram Bridge
    GET /restart/all?token=<token>       — 重启两者
    GET /status?token=<token>            — 查看当前状态
"""

import argparse
import subprocess
import sys
import json
import secrets
import os
from pathlib import Path
from datetime import datetime
from functools import wraps

from flask import Flask, jsonify, request, abort

# ══════════════════════════════════════════════════════════════════════════════
# 配置
# ══════════════════════════════════════════════════════════════════════════════

TOOLS_FILE = Path("D:/AI项目/TOOLS.md")
DEFAULT_TOKEN = "oc-restart-token-2026"

def load_token() -> str:
    """从 TOOLS.md 读取 RESTART_API_TOKEN"""
    if TOOLS_FILE.exists():
        content = TOOLS_FILE.read_text(encoding="utf-8")
        for line in content.splitlines():
            if line.startswith("RESTART_API_TOKEN="):
                return line.split("=", 1)[1].strip()
    return DEFAULT_TOKEN

TOKEN = load_token()

# ══════════════════════════════════════════════════════════════════════════════
# OpenClaw 操作
# ══════════════════════════════════════════════════════════════════════════════

def check_openclaw_status() -> dict:
    """检查 OpenClaw Gateway 状态"""
    try:
        import urllib.request
        req = urllib.request.Request("http://127.0.0.1:18789/api/status")
        req.add_header("Accept", "application/json")
        with urllib.request.urlopen(req, timeout=3) as resp:
            data = json.loads(resp.read())
            return {"running": True, "detail": data}
    except Exception:
        return {"running": False, "detail": None}


def check_bridge_status() -> dict:
    """检查 Telegram Bridge 进程状态"""
    try:
        result = subprocess.run(
            ["powershell", "-Command",
             "Get-Process python -ErrorAction SilentlyContinue | "
             "Where-Object { $_.CommandLine -match 'bridge|tg_claude' } | "
             "Select-Object Id, ProcessName, CPU, WorkingSet64 | "
             "ConvertTo-Json -Compress"],
            capture_output=True, text=True, timeout=10
        )
        if result.stdout.strip():
            data = json.loads(result.stdout)
            return {"running": True, "detail": data}
        return {"running": False, "detail": None}
    except Exception:
        return {"running": False, "detail": None}


def restart_openclaw() -> dict:
    """通过 openclaw 命令重启 Gateway"""
    try:
        result = subprocess.run(
            ["openclaw", "gateway", "restart"],
            capture_output=True, text=True, timeout=30
        )
        return {
            "success": result.returncode == 0,
            "stdout": result.stdout[:200],
            "stderr": result.stderr[:200],
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


def restart_bridge() -> dict:
    """杀掉并重启 Telegram Bridge 进程"""
    try:
        # 杀掉现有 bridge 进程
        subprocess.run(
            ["powershell", "-Command",
             "Get-Process python -ErrorAction SilentlyContinue | "
             "Where-Object { $_.CommandLine -match 'bridge|tg_claude' } | "
             "Stop-Process -Force"],
            capture_output=True, timeout=10
        )
        # 重新启动
        bridge_script = Path("C:/bridge/tg_claude_bridge.py")
        if not bridge_script.exists():
            return {"success": False, "error": "Bridge script not found at C:/bridge/tg_claude_bridge.py"}

        subprocess.Popen(
            [sys.executable, str(bridge_script)],
            cwd=str(bridge_script.parent),
            creationflags=subprocess.DETACHED_PROCESS if hasattr(subprocess, 'DETACHED_PROCESS') else 0,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return {"success": True, "message": "Bridge restart initiated"}
    except Exception as e:
        return {"success": False, "error": str(e)}


def restart_all() -> dict:
    """重启 OpenClaw Gateway 和 Bridge"""
    oc = restart_openclaw()
    br = restart_bridge()
    return {
        "openclaw": oc,
        "bridge": br,
        "timestamp": datetime.now().isoformat(),
    }


# ══════════════════════════════════════════════════════════════════════════════
# Flask App
# ══════════════════════════════════════════════════════════════════════════════

app = Flask(__name__)

def require_token(f):
    """Token 验证装饰器"""
    @wraps(f)
    def decorated(*args, **kwargs):
        token = request.args.get("token", "")
        if not secrets.compare_digest(token, TOKEN):
            abort(401, description="Invalid token")
        return f(*args, **kwargs)
    return decorated


@app.route("/health")
def health():
    """健康检查，无需认证"""
    return jsonify({
        "status": "ok",
        "timestamp": datetime.now().isoformat(),
        "api_version": "1.0",
    })


@app.route("/status")
@require_token
def status():
    """查看各服务状态"""
    oc = check_openclaw_status()
    br = check_bridge_status()
    return jsonify({
        "openclaw_gateway": oc,
        "telegram_bridge": br,
        "timestamp": datetime.now().isoformat(),
    })


@app.route("/restart/openclaw")
@require_token
def do_restart_openclaw():
    """重启 OpenClaw Gateway"""
    result = restart_openclaw()
    return jsonify({
        "action": "restart_openclaw",
        **result,
        "timestamp": datetime.now().isoformat(),
    })


@app.route("/restart/bridge")
@require_token
def do_restart_bridge():
    """重启 Telegram Bridge"""
    result = restart_bridge()
    return jsonify({
        "action": "restart_bridge",
        **result,
        "timestamp": datetime.now().isoformat(),
    })


@app.route("/restart/all")
@require_token
def do_restart_all():
    """重启所有服务"""
    result = restart_all()
    return jsonify({
        "action": "restart_all",
        **result,
    })


@app.errorhandler(401)
def unauthorized(e):
    return jsonify({"error": "Unauthorized", "message": str(e.description)}), 401


@app.errorhandler(500)
def server_error(e):
    return jsonify({"error": "Internal server error", "message": str(e)}), 500


# ══════════════════════════════════════════════════════════════════════════════
# 启动
# ══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="OpenClaw Remote Restart API")
    parser.add_argument("--port", type=int, default=5000, help="Port to listen on (default: 5000)")
    parser.add_argument("--host", type=str, default="0.0.0.0", help="Host to bind (default: 0.0.0.0)")
    args = parser.parse_args()

    print(f"[restart_api] Starting on {args.host}:{args.port}")
    print(f"[restart_api] Token: {TOKEN[:8]}...")
    print(f"[restart_api] Endpoints:")
    print(f"  GET /health")
    print(f"  GET /status?token=<token>")
    print(f"  GET /restart/openclaw?token=<token>")
    print(f"  GET /restart/bridge?token=<token>")
    print(f"  GET /restart/all?token=<token>")

    app.run(host=args.host, port=args.port, debug=False)
