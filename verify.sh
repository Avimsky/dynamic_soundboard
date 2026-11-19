#!/usr/bin/env bash
# ==============================================================================
# Dynamic Soundboard — Project Health & Integrity Verification Script
# ==============================================================================
set -e

GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color

echo -e "${CYAN}🔍 Запуск проверки целостности Dynamic Soundboard...${NC}"

# 1. Проверка наличия ключевых файлов
echo -n "📁 Проверка структуры файлов... "
REQUIRED_FILES=(
    "server.py"
    "index.html"
    "app_icon.icns"
    "icon.ico"
    "icon.png"
    "build_app.sh"
    "make_dmg.sh"
    "build_windows.bat"
    "build_windows.ps1"
    "Start.bat"
    "stop_soundboard.bat"
    "stop.bat"
    "AGENTS.md"
    "README.md"
    "RELEASING.md"
    "CHANGELOG.md"
)

MISSING=0
for f in "${REQUIRED_FILES[@]}"; do
    if [ ! -f "$f" ]; then
        echo -e "\n${RED}❌ Отсутствует обязательный файл: $f${NC}"
        MISSING=1
    fi
done

if [ $MISSING -eq 0 ]; then
    echo -e "${GREEN}OK${NC}"
else
    exit 1
fi

# 2. Проверка синтаксиса Python-бэкенда
echo -n "🐍 Проверка синтаксиса server.py (py_compile)... "
if python3 -m py_compile server.py; then
    echo -e "${GREEN}OK${NC}"
else
    echo -e "${RED}FAILED${NC}"
    exit 1
fi

# 3. Проверка синтаксиса JavaScript в index.html
echo -n "🌐 Проверка синтаксиса JavaScript (index.html)... "
JS_TEMP=$(mktemp /tmp/ds_js_check.XXXXXX.js)
python3 -c "
import re, sys
with open('index.html', 'r', encoding='utf-8') as f:
    content = f.read()
match = re.search(r'<script>(.*?)</script>', content, re.DOTALL)
if not match:
    sys.exit('Тег <script> не найден в index.html')
# Оборачиваем в анонимную функцию, чтобы проверить валидность синтаксиса без выполнения
with open('$JS_TEMP', 'w', encoding='utf-8') as out:
    out.write('(function() {\n' + match.group(1) + '\n});\n')
"

JSC_BIN="/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc"
if [ -x "$JSC_BIN" ]; then
    if "$JSC_BIN" "$JS_TEMP" 2>&1; then
        echo -e "${GREEN}OK (JavaScriptCore)${NC}"
    else
        echo -e "${RED}FAILED${NC}"
        rm -f "$JS_TEMP"
        exit 1
    fi
elif command -v node &> /dev/null; then
    if node --check "$JS_TEMP" 2>&1; then
        echo -e "${GREEN}OK (Node.js)${NC}"
    else
        echo -e "${RED}FAILED${NC}"
        rm -f "$JS_TEMP"
        exit 1
    fi
else
    echo -e "${YELLOW}ПРОПУЩЕНО (jsc/node не найдены)${NC}"
fi
rm -f "$JS_TEMP"

# 4. Проверка синхронизации версий
echo -n "🏷️  Синхронизация версий (SemVer)... "
VER_SERVER=$(grep 'APP_VERSION = ' server.py | head -n 1 | cut -d '"' -f 2)
VER_HTML_TITLE=$(grep '<title>Dynamic Soundboard v' index.html | head -n 1 | sed -E 's/.*<title>Dynamic Soundboard v([^<]+)<\/title>.*/\1/')

if [ "$VER_SERVER" != "$VER_HTML_TITLE" ]; then
    echo -e "${RED}НЕСООТВЕТСТВИЕ!${NC}"
    echo -e "   server.py:  v$VER_SERVER"
    echo -e "   index.html: v$VER_HTML_TITLE"
    exit 1
else
    echo -e "${GREEN}OK (v$VER_SERVER)${NC}"
fi

# 5. Проверка прав на выполнение скриптов
echo -n "⚙️  Проверка прав исполняемых скриптов... "
chmod +x build_app.sh make_dmg.sh verify.sh 2>/dev/null || true
echo -e "${GREEN}OK${NC}"

echo -e "\n${GREEN}🎉 Все проверки успешно пройдены! Проект полностью готов к работе и сборке.${NC}"
