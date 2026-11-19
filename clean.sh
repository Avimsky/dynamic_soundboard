#!/usr/bin/env bash
# ==============================================================================
# Dynamic Soundboard — Скрипт очистки временных файлов и артефактов сборки
# ==============================================================================
set -e

echo "🧹 Очистка временных файлов, кешей и артефактов сборки..."

# Завершить запущенные локальные процессы (если есть)
killall "Dynamic Soundboard" 2>/dev/null || true

# Удаление временных файлов сборщика и кэша
rm -rf build dist dmg_staging __pycache__ "Dynamic Soundboard.spec"
rm -f *.bak 0_0.png *.pyc .DS_Store
find . -name ".DS_Store" -delete 2>/dev/null || true
find . -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true

echo "✅ Проект очищен! Директория готова к чистой передаче или архивации."
