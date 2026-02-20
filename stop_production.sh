#!/bin/bash
# ==========================================
# Decipher Production Stop Script
# ==========================================

echo "=========================================="
echo "🛑 Stopping Decipher Production Services"
echo "=========================================="

# Stop Gunicorn
if pgrep -f "gunicorn.*app:app" > /dev/null 2>&1; then
    pkill -f "gunicorn.*app:app"
    echo "✅ Gunicorn stopped"
else
    echo "ℹ️  Gunicorn not running"
fi

# Stop any Flask dev server
if pgrep -f "python.*app.py" > /dev/null 2>&1; then
    pkill -f "python.*app.py"
    echo "✅ Flask stopped"
fi

# Stop Nginx
if pgrep -f "nginx" > /dev/null 2>&1; then
    sudo nginx -s stop 2>/dev/null || sudo pkill nginx 2>/dev/null
    echo "✅ Nginx stopped"
else
    echo "ℹ️  Nginx not running"
fi

# Stop Vite if running
if pgrep -f "vite" > /dev/null 2>&1; then
    pkill -f "vite"
    echo "✅ Vite stopped"
fi

echo ""
echo "=========================================="
echo "✅ All services stopped"
echo "=========================================="









