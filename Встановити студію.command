#!/bin/zsh
# One double click on a new Mac: checks everything VideoKey Studio needs and puts in what can be installed without the
# author (Python packages, ffmpeg and node through Homebrew, the Whisper model, the Razgon kit with its Node packages,
# the Playwright Chromium for motion code), then starts the studio. What needs the author (Homebrew itself, the Claude and
# ChatGPT apps with their sign-in, the Pixabay key) is listed with the exact step (user, 2 December 2026: «все необхідне
# було в студії»).
cd "${0:A:h}"
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
if ! command -v python3 >/dev/null 2>&1 || ! command -v git >/dev/null 2>&1; then
  echo "Спершу потрібні інструменти розробника Apple (Python 3 і Git). Зараз відкриється їх встановлення."
  xcode-select --install
  echo "Коли встановлення завершиться, відкрийте цей файл ще раз."
  read -k 1 "?Натисніть будь-яку клавішу, щоб закрити вікно."
  exit 1
fi
echo "Перевіряю й встановлюю все потрібне для VideoKey Studio. Це може тривати кілька хвилин."
echo
if python3 tools/doctor.py --install; then
  echo
  echo "Усе встановлено. Запускаю студію."
  exec "./Запустить студию.command"
fi
echo
echo "Встановіть те, що позначено хрестиком, за підказками вище, і відкрийте цей файл ще раз."
read -k 1 "?Натисніть будь-яку клавішу, щоб закрити вікно."
