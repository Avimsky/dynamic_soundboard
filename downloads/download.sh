#!/bin/bash
set -e

if ! command -v yt-dlp &> /dev/null; then
    echo "ОШИБКА: yt-dlp не найден! Установите через brew install yt-dlp"
    exit 1
fi

if [ ! -f links.txt ]; then
    echo "ОШИБКА: Файл links.txt не найден!"
    exit 1
fi

mkdir -p "../library/_INCOMING"

echo "=== Запуск скачивания треков с созданием файлов обложек (.jpg) ==="
yt-dlp \
  -a links.txt \
  -x --audio-format mp3 --audio-quality 0 \
  --write-thumbnail \
  --convert-thumbnails jpg \
  --embed-thumbnail \
  --add-metadata \
  --ignore-errors \
  -o "../library/_INCOMING/%(title)s.%(ext)s"

echo "=== Готово! Аудио и обложки сохранены в library/_INCOMING ==="
