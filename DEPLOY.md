# Деплой GitHub popularity bot на Ubuntu/Debian

Код хранится в `web3ai4u/Github_repo_news`. Сначала дождитесь, пока PR с изменениями будет влит в `main`, затем выполняйте шаги на VPS. Не отправляйте токены и ключи в чат.

---

## Шаг 1. Сбор доступов (без VPS и кода)

### Цель шага
Получить 5 значений для `.env`.

### Файлы
Не создаются. Значения храните локально (менеджер паролей / заметки), в чат не отправлять.

### Действия

1.1 **Бот.** Telegram → `@BotFather` → `/newbot` → имя (например `GitHub Weekly Digest`) → username (например `my_weekly_digest_bot`) → **сохраните токен**.

1.2 **Группы.** Добавьте бота **администратором** в каждую группу (2–5 шт.). Право «Отправка сообщений» обязательно. В каждой группе напишите любое сообщение.

1.3 **chat_id групп.** В браузере откройте (подставив свой токен):

```text
https://api.telegram.org/bot<ВАШ_ТОКЕН_БОТА>/getUpdates
```

Найдите фрагменты вида `"chat":{"id":-1001111111111,"title":"..."}`. Эти отрицательные ID — `TELEGRAM_CHAT_IDS` (через запятую). URL с токеном не публикуйте и не снимайте на скриншот для чата.

1.4 **ADMIN_CHAT_ID.** Напишите боту `/start` в личку, снова откройте `getUpdates` — первый `chat.id` (положительный, ваш личный).

1.5 **GITHUB_TOKEN.** github.com → Settings → Developer settings → Personal access tokens → **Tokens (classic)** → Generate new token (classic) → срок на выбор → галочки (scopes) **не отмечать** (чтение публичных данных и так разрешено) → сохраните.

1.6 **OPENROUTER_API_KEY.** openrouter.ai → Sign in → Keys → Create key → сохраните.

### Проверка

У вас собраны: `TELEGRAM_BOT_TOKEN`, `ADMIN_CHAT_ID`, `TELEGRAM_CHAT_IDS` (2–5 значений), `GITHUB_TOKEN`, `OPENROUTER_API_KEY`.

### Ожидаемый результат

Все 5 значений получены и сохранены локально; в чат отправлен только отчёт вида «Шаг 1, OK, значения есть».

```text
Ожидаю ответ пользователя в формате:
[Шаг 1]
Статус: OK / ERROR / ADAPT
Команда: -
Вывод: -
Что изменялось вручную: -
```

---

## Шаг 2. Скачать код на VPS

Код этого бота находится в `web3ai4u/Github_repo_news`. Сначала дождитесь, пока изменения будут влиты в `main`. От root выполните:

```bash
apt update
apt install -y git python3 python3-venv
adduser --system --group --home /home/github-digest github-digest
runuser -u github-digest -- git clone \
  https://github.com/web3ai4u/Github_repo_news.git \
  /home/github-digest/github-weekly-digest
```

Если пользователь `github-digest` уже существует, пропустите `adduser`. Бот запускается под этим отдельным пользователем, а не от `root`.

Проверьте содержимое:

```bash
ls /home/github-digest/github-weekly-digest/src
```

---

## Шаг 3. Python-окружение

### Цель шага
venv с зависимостями.

### Файлы
| Путь | Действие | Назначение |
|---|---|---|
| `/home/github-digest/github-weekly-digest/venv/` | создать | изолированное окружение Python |

### Команды

```bash
APP=/home/github-digest/github-weekly-digest
runuser -u github-digest -- python3 -m venv "$APP/venv"
runuser -u github-digest -- "$APP/venv/bin/pip" install --upgrade pip
runuser -u github-digest -- "$APP/venv/bin/pip" install -r "$APP/requirements.txt"
```

Пакет `python3-venv` устанавливается на шаге 2.

Нужен Python 3.10+ (на Ubuntu 22.04/24.04 — штатный).

### Проверка

```bash
/home/github-digest/github-weekly-digest/venv/bin/python -c "import requests, dotenv; print('deps OK')"
```

### Ожидаемый результат
```text
deps OK
```

---

## Шаг 4. Файл .env с секретами

### Цель шага
Рабочая конфигурация с правами 600.

### Файлы
| Путь | Действие | Назначение |
|---|---|---|
| `/home/github-digest/github-weekly-digest/.env` | создать | секреты и настройки (в Git не попадает) |

### Команды

```bash
APP=/home/github-digest/github-weekly-digest
cp "$APP/.env.example" "$APP/.env"
nano "$APP/.env"
chown github-digest:github-digest "$APP/.env"
chmod 600 "$APP/.env"
```

В nano заполните только эти строки (значения из шага 1):

```text
TELEGRAM_BOT_TOKEN=токен_от_BotFather
ADMIN_CHAT_ID=ваш_личный_chat_id
TELEGRAM_CHAT_IDS=-100...,​-100...
GITHUB_TOKEN=ghp_...
OPENROUTER_API_KEY=sk-or-...
```

Остальные параметры оставьте как есть (`PUBLISH_ON_START=0` — публикация по ежедневному расписанию в 09:00 МСК).

### Проверка

```bash
APP=/home/github-digest/github-weekly-digest
runuser -u github-digest -- "$APP/venv/bin/python" -m src.main status
runuser -u github-digest -- bash "$APP/scripts/check.sh"
```

### Ожидаемый результат
Блок «Состояние бота:» с правильным числом групп и временем следующей публикации, затем `OK: базовые проверки пройдены`.

---

## Шаг 5. Первый срез и тестовая отправка в личку

### Цель шага
Убедиться, что сбор данных и доставка работают, до подключения автопостинга.

### Файлы
| Путь | Действие | Назначение |
|---|---|---|
| `/home/github-digest/github-weekly-digest/data/bot.db` | создать (автоматически) | база: срезы, отправленное, состояние |

### Команды

```bash
APP=/home/github-digest/github-weekly-digest
runuser -u github-digest -- "$APP/venv/bin/python" -m src.main snapshot
runuser -u github-digest -- "$APP/venv/bin/python" -m src.main test
```

Вторая команда работает 1–3 минуты (сбор релизов и комментарии LLM).

### Проверка
Первый `snapshot` создаёт исходную точку. Пока не накопится второй срез через сутки, тестовый топ будет пустым; повторите `/test` на следующий день.

### Ожидаемый результат
```text
OK: срез сохранён, репозиториев: <N>          # N обычно 300-1000
Топ за последние 24 часа пока не собран.      # первый день, ещё нет базового среза
```
Если ключ OpenRouter не вписан — тексты будут шаблонными, это нормально для проверки. В группы ничего не уходит.

---

## Шаг 6. Сервис systemd (автозапуск и расписание)

### Цель шага
Демон работает постоянно: команды бота + срезы и выпуск ежедневно в 09:00 МСК.

### Файлы
| Путь | Действие | Назначение |
|---|---|---|
| `/etc/systemd/system/github-digest.service` | создать | автозапуск демона |
| `/home/github-digest/github-weekly-digest/deploy/github-digest.service.template` | источник | шаблон юнита |

### Команды

```bash
APP=/home/github-digest/github-weekly-digest
sed "s|__APP_DIR__|$APP|; s|__APP_USER__|github-digest|" \
  "$APP/deploy/github-digest.service.template" > /tmp/github-digest.service
cat /tmp/github-digest.service
cp /tmp/github-digest.service /etc/systemd/system/github-digest.service
systemctl daemon-reload
systemctl enable --now github-digest
```

### Проверка

```bash
systemctl status github-digest --no-pager -n 3
journalctl -u github-digest -n 10 --no-pager
```

И в Telegram: `/status`, затем `/test`.

### Ожидаемый результат
`Active: active (running)`; в журнале строка `Демон запущен: ежедневный выпуск в 09:00 МСК, срезы ежедневно в 09:00 МСК`; `/status` показывает расписание.

---

## Шаг 7. Контроль первого ежедневного выпуска и откат

### Цель шага
Подтвердить плановую публикацию и знать способ отката.

### Проверка (на следующий день после 09:00 МСК)

```bash
journalctl -u github-digest --since today --no-pager
```

Топ приходит во все группы из `TELEGRAM_CHAT_IDS`.

### Первый выпуск, если не хотите ждать следующего слота
- в Telegram боту: `/run` — немедленный полный выпуск в группы;
- либо в `.env` поставить `PUBLISH_ON_START=1` и выполнить `systemctl restart github-digest`.

### Откат
```bash
systemctl disable --now github-digest
```
Сервис остановлен и не запускается при загрузке; `data/bot.db` сохраняется.

### Чеклист регламента
- [x] Команды готовы для копирования, пути абсолютные
- [x] Секреты только в `.env` (600), в Git/логах/чате их нет
- [x] Административные команды — только от `ADMIN_CHAT_ID`; `/top` доступна всем, но ограничена одним запросом в час
- [x] Ошибки не скрываются: журнал `journalctl -u github-digest`
- [x] Повторы сетевых запросов ограничены, таймауты заданы
- [x] Откат описан: disable --now, данные остаются
- [x] Ручные `/run` и `/test` принимаются только от `ADMIN_CHAT_ID`

## Получить топ вручную через Telegram

После того, как изменения влиты в `main`, обновить код на VPS:

```bash
APP=/home/github-digest/github-weekly-digest
runuser -u github-digest -- git -C "$APP" pull --ff-only
systemctl restart github-digest
systemctl status github-digest --no-pager -n 3
```

В личном чате с ботом или в группе отправьте `/top` (в группе можно использовать `/top@имя_бота`). Бот обновит срез GitHub и пришлёт топ-12 в этот чат. Команда доступна всем участникам, но действует общий лимит: **один запрос в час на весь бот**, независимо от чата. При превышении бот сообщит, через сколько можно повторить.

Если база уже содержит срез за предыдущий день, список появится сразу. При первом запуске на пустой базе бот ответит, что данных пока недостаточно: оставьте сервис работать сутки и запросите `/top` снова после следующего среза.
