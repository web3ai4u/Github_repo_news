# Деплой github-weekly-digest по шагам (формат OPER.FILE)

Работаем по одному проверяемому шагу. После каждого шага присылайте отчёт:

```text
[Шаг N]
Статус: OK / ERROR / ADAPT
Команда:
Вывод:
Что изменялось вручную:
```

При ошибке присылайте полный вывод без сокращений — не перехожу к следующему шагу, пока проверка текущего не пройдена. Токены и ключи **не присылайте в чат** — только факт «значение получено».

Подразумевается: JuiceSSH на Android, VPS с Ubuntu/Debian, ваш обычный пользователь с sudo.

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

## Шаг 2. Репозиторий с кодом на GitHub

### Цель шага
Код проекта доступен для `git clone` с VPS.

### Файлы
| Путь | Действие | Назначение |
|---|---|---|
| `github-weekly-digest/` (весь проект из архива) | загрузить | исходный код и конфигурация |

### Команды (веб-интерфейс GitHub, с телефона тоже работает)

1. github.com → **New repository** → имя `github-weekly-digest` → **Private** → Create (без README).
2. **Add file → Upload files** → перетащите содержимое распакованного архива так, чтобы структура сохранилась: `src/`, `deploy/`, `scripts/`, `tests/`, `README.md`, `DEPLOY.md`, `requirements.txt`, `.env.example`, `.gitignore`.
3. Commit changes.

### Проверка
В веб-интерфейсе репозитория открываются `src/main.py` и `deploy/github-digest.service.template`.

### Ожидаемый результат
Репозиторий создан, файлы лежат с сохранённой структурой каталогов.

---

## Шаг 3. Код на VPS

### Цель шага
Каталог `$HOME/github-weekly-digest` с кодом на VPS.

### Файлы
| Путь | Действие | Назначение |
|---|---|---|
| `$HOME/github-weekly-digest/` | создать (clone) | рабочая копия проекта |

### Команды

```bash
GH_USER=ваш_логин_на_github
git clone https://github.com/$GH_USER/github-weekly-digest.git $HOME/github-weekly-digest
```

### Проверка

```bash
ls $HOME/github-weekly-digest/src
```

### Ожидаемый результат
Список: `__init__.py  config.py  digest.py  github_client.py  llm_client.py  main.py  scheduler.py  storage.py  telegram_client.py`

---

## Шаг 4. Python-окружение

### Цель шага
venv с зависимостями.

### Файлы
| Путь | Действие | Назначение |
|---|---|---|
| `$HOME/github-weekly-digest/venv/` | создать | изолированное окружение Python |

### Команды

```bash
cd $HOME/github-weekly-digest
python3 --version
python3 -m venv venv
venv/bin/pip install --upgrade pip
venv/bin/pip install -r requirements.txt
```

Если команда `python3 -m venv venv` падает (нет модуля venv) — это изменение системы, требуется ваше подтверждение:

```bash
sudo apt update && sudo apt install -y python3-venv
```

Нужен Python 3.10+ (на Ubuntu 22.04/24.04 — штатный).

### Проверка

```bash
venv/bin/python -c "import requests, dotenv; print('deps OK')"
```

### Ожидаемый результат
```text
deps OK
```

---

## Шаг 5. Файл .env с секретами

### Цель шага
Рабочая конфигурация с правами 600.

### Файлы
| Путь | Действие | Назначение |
|---|---|---|
| `$HOME/github-weekly-digest/.env` | создать | секреты и настройки (в Git не попадает) |

### Команды

```bash
cd $HOME/github-weekly-digest
cp .env.example .env
chmod 600 .env
nano .env
```

В nano заполните только эти строки (значения из шага 1):

```text
TELEGRAM_BOT_TOKEN=токен_от_BotFather
ADMIN_CHAT_ID=ваш_личный_chat_id
TELEGRAM_CHAT_IDS=-100...,​-100...
GITHUB_TOKEN=ghp_...
OPENROUTER_API_KEY=sk-or-...
```

Остальные параметры оставьте как есть (`PUBLISH_ON_START=0` — первый выпуск придёт в ближайшее воскресенье 09:00 МСК).

### Проверка

```bash
cd $HOME/github-weekly-digest
venv/bin/python -m src.main status
bash scripts/check.sh
```

### Ожидаемый результат
Блок «Состояние бота:» с правильным числом групп и временем следующей публикации, затем `OK: базовые проверки пройдены`.

---

## Шаг 6. Первый срез и тестовая отправка в личку

### Цель шага
Убедиться, что сбор данных и доставка работают, до подключения автопостинга.

### Файлы
| Путь | Действие | Назначение |
|---|---|---|
| `$HOME/github-weekly-digest/data/bot.db` | создать (автоматически) | база: срезы, отправленное, состояние |

### Команды

```bash
cd $HOME/github-weekly-digest
venv/bin/python -m src.main snapshot
venv/bin/python -m src.main test
```

Вторая команда работает 1–3 минуты (сбор релизов и комментарии LLM).

### Проверка
Смотрите Telegram: бот должен прислать вам в личку два сообщения `[ТЕСТ] Практический топ-10 ...` и `[ТЕСТ] Топ-10 ... по скачиваниям ...`.

### Ожидаемый результат
```text
OK: срез сохранён, репозиториев: <N>          # N обычно 300-1000
Готово.
Практический топ: 10 репозиториев.
Топ по скачиваниям: 10 репозиториев.
Получателей: 1.
```
Если ключ OpenRouter не вписан — тексты будут шаблонными, это нормально для проверки. В группы ничего не уходит.

---

## Шаг 7. Сервис systemd (автозапуск и расписание)

### Цель шага
Демон работает постоянно: команды бота + срезы ежедневно в 04:00 + выпуск по вс 09:00 МСК.

### Файлы
| Путь | Действие | Назначение |
|---|---|---|
| `/etc/systemd/system/github-digest.service` | создать | автозапуск демона |
| `$HOME/github-weekly-digest/deploy/github-digest.service.template` | источник | шаблон юнита |

### Команды

Действия с `sudo` меняют систему — по регламенту требую вашего подтверждения:

```bash
cd $HOME/github-weekly-digest
sed "s|__APP_DIR__|$HOME/github-weekly-digest|; s|__APP_USER__|$USER|" deploy/github-digest.service.template > /tmp/github-digest.service
cat /tmp/github-digest.service
sudo cp /tmp/github-digest.service /etc/systemd/system/github-digest.service
sudo systemctl daemon-reload
sudo systemctl enable --now github-digest
```

### Проверка

```bash
systemctl status github-digest --no-pager -n 3
journalctl -u github-digest -n 10 --no-pager
```

И в Telegram: `/status`, затем `/test`.

### Ожидаемый результат
`Active: active (running)`; в журнале строка `Демон запущен: выпуск по вс 09:00 МСК, срезы ежедневно в 04:00 МСК`; `/status` показывает расписание.

---

## Шаг 8. Контроль первого еженедельного выпуска и откат

### Цель шага
Подтвердить плановую публикацию и знать способ отката.

### Проверка (в ближайшее воскресенье после 09:00 МСК)

```bash
journalctl -u github-digest --since today --no-pager
```

Оба поста приходят во все группы из `TELEGRAM_CHAT_IDS`.

### Первый выпуск, если не хотите ждать воскресенья
- в Telegram боту: `/run` — немедленный полный выпуск в группы;
- либо в `.env` поставить `PUBLISH_ON_START=1` и `sudo systemctl restart github-digest`.

### Откат
```bash
sudo systemctl disable --now github-digest
```
Сервис остановлен и не запускается при загрузке; `data/bot.db` сохраняется.

### Чеклист регламента
- [x] Команды готовы для копирования, пути абсолютные
- [x] Секреты только в `.env` (600), в Git/логах/чате их нет
- [x] Команды бота — только от `ADMIN_CHAT_ID`
- [x] Ошибки не скрываются: журнал `journalctl -u github-digest`
- [x] Повторы сетевых запросов ограничены, таймауты заданы
- [x] Откат описан: disable --now, данные остаются
- [x] Публикация в группы согласована (режим «Автопост» выбран вами), ручные `/run` и `/test` — только от вас
