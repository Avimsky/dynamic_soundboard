#!/bin/bash
cd /Users/edya/separated/epic_audio

# Завершаем старый процесс на порту 8000, если он висит
kill -9 $(lsof -ti:8000) 2>/dev/null

# Запускаем сервер Python в фоне
python3 server.py > /dev/null 2>&1 &

# Ждем 0.5 секунды старта сокета
sleep 0.5

# Открываем страницу в браузере по умолчанию
open http://localhost:8000
