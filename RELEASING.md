# Регламент релизов и версионирования (Release Policy)

Настоящий документ определяет общепринятые стандарты версионирования, структуру журнала изменений и порядок подготовки релизов приложения **Dynamic Soundboard**.

---

## 1. Стандарт версионирования (Semantic Versioning 2.0.0)

Формат номера версии: `MAJOR.MINOR.PATCH` (например, `1.0.0`)

1. **`MAJOR` (Мажорная версия)** увеличивается, если вносятся несовместимые с предыдущими версиями изменения:
   - Изменение структуры папок хранения данных (`~/Music/DynamicSoundboard/`), не поддерживающее старые файлы.
   - Ломающие изменения схемы `config.json` без автоматической миграции.
   - Изменение сетевого протокола или эндпоинтов, делающее старый UI или API несовместимыми.
   
2. **`MINOR` (Минорная версия)** увеличивается, если добавляется новая функциональность с сохранением обратной совместимости:
   - Добавление новых каналов/дек, новых аудио-эффектов или режимов кроссфейда.
   - Поддержка новых хоткеев, жестов или интеграций (MIDI, стрим-палубы, WebSockets).
   - Поддержка новых источников импорта или интеграций с браузерами.
   - Новые крупные панели интерфейса.

3. **`PATCH` (Патч / Исправление)** увеличивается, если вносятся исключительно исправления ошибок и мелкие улучшения:
   - Исправления верстки и адаптивности CSS.
   - Устранение гонок и утечек в Web Audio API.
   - Исправления парсинга YouTube-ссылок или ошибок скачивания.
   - Повышение надежности файловых операций (Unicode, права доступа).

---

## 2. Ведение журнала изменений (Keep a Changelog)

Все пользовательские изменения фиксируются в файле `CHANGELOG.md` на русском языке.

### Структура секций для каждой версии:
- **`Добавлено (Added)`** — новые возможности, интерфейсы, команды, поддержка форматов.
- **`Изменено (Changed)`** — изменения в существующей функциональности или поведении интерфейса.
- **`Устарело (Deprecated)`** — функции, которые пока работают, но планируются к удалению.
- **`Удалено (Removed)`** — удаленные устаревшие функции.
- **`Исправлено (Fixed)`** — любые исправления багов и дефектов верстки.
- **`Безопасность (Security)`** — устранение уязвимостей, изоляция путей, защита от инъекций.

---

## 3. Чеклист выпуска релиза (Release Runbook)

### Шаг 1. Проверка чистоты и синтаксиса
```bash
# 1. Проверка синтаксиса Python-бэкенда
python3 -m py_compile server.py

# 2. Проверка валидности HTML/JS и целостности проекта
./verify.sh
```

### Шаг 2. Поднятие версии в коде (Version Bump)
1. **`server.py`**: обновить `APP_VERSION = "X.Y.Z"`.
2. **`index.html`**:
   - `<title>Dynamic Soundboard vX.Y.Z</title>`
   - Плашка версии в панели «Инструменты»: `<span>vX.Y.Z</span>`
   - Заголовок окна справки `guideModal`: `<h2>... vX.Y.Z ...</h2>`
3. **`make_dmg.sh`**: обновить `VERSION="X.Y.Z"`.

### Шаг 3. Фиксация в `CHANGELOG.md`
- Создать секцию `## [X.Y.Z] — YYYY-MM-DD` со списком изменений.

### Шаг 4. Сборка дистрибутивов

#### Сборка macOS DMG:
```bash
# Перейдите в корень репозитория
cd "$(git rev-parse --show-toplevel 2>/dev/null || pwd)"

# 1. Очистка старых артефактов
killall Python python3 2>/dev/null || true
rm -rf build dist dmg_staging __pycache__ "Dynamic Soundboard.spec" *.bak

# 2. Компиляция через PyInstaller
/opt/homebrew/bin/pyinstaller --noconfirm --onedir --windowed \
  --name "Dynamic Soundboard" \
  --add-data "index.html:." \
  --icon "app_icon.icns" \
  server.py

# 3. Сборка DMG с версией
./make_dmg.sh

# 4. Проверка результата
ls -lh DynamicSoundboard.dmg DynamicSoundboard-*.dmg
```

#### Сборка Windows ZIP:
```powershell
Set-Location "C:\Projects\DynamicSoundboard"

# 1. Очистка
Remove-Item -Recurse -Force build, dist, *.spec, *.bak -ErrorAction SilentlyContinue

# 2. Компиляция
pyinstaller --noconfirm --onedir --windowed `
  --name "Dynamic Soundboard" `
  --add-data "index.html;." `
  --icon "icon.ico" `
  server.py

# 3. Упаковка в ZIP
Compress-Archive -Path "dist\Dynamic Soundboard\*" -DestinationPath "DynamicSoundboard_Windows_vX.Y.Z.zip" -Force
```

### Шаг 5. Фиксация в Git и тегирование
```bash
git add server.py index.html make_dmg.sh CHANGELOG.md RELEASING.md AGENTS.md
git commit -m "chore(release): bump version to vX.Y.Z"
git tag -a "vX.Y.Z" -m "Release vX.Y.Z"
# git push origin main --tags
```

### Автоматические проверки в GitHub Actions

- При открытии или обновлении pull request в main / master и при push в эти ветки запускается только `Verify source` (`verify.sh`), без сборки установщиков.
- Полная сборка `.dmg` и `.zip` с публикацией GitHub Release запускается только после push тега `vX.Y.Z`. Перед сборкой проверяются целостность проекта, совпадение версии в `server.py`, HTML-заголовке, резервной версии `make_dmg.sh` и теге.
- Для тестовой сборки без публикации выберите **Actions → Build Release (macOS & Windows) → Run workflow** и нужную ветку. Публикация при ручном запуске отключена, даже если выбран тег.
- Временные артефакты Actions хранятся 7 дней; опубликованные файлы GitHub Release остаются доступны независимо от срока хранения артефактов.

Тегируйте только проверенный и согласованный коммит. Не создавайте тег ради проверки CI.
