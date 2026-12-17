# Github_repo_news

Daily **GitHub popularity digest** for Telegram: daily snapshots, 24-hour star/fork growth ranking, and optional Russian LLM commentary with practical usage ideas.

The public GitHub API does not expose views or clone traffic for arbitrary repositories; those metrics require repository write access. The bot therefore ranks public repositories using measured daily growth in stars and forks and explains this limitation in each post.

## Связка с сайтом

Публичный журнал и «радар» перспективных репозиториев живут на сайте:

- Репозиторий сайта: [web3ai4u/My-ideas](https://github.com/web3ai4u/My-ideas)
- Страница радара (после деплоя Pages): `/radar/`
- Workflow: `Sync repo journal` — ежедневно тянет:
  1. **свои** новые репо → черновики `_news` с блоком «Боль / Что делает»
  2. **перспективные репо со всего GitHub** (та же practical-логика: stars, activity, topics AI/agents/tools, без awesome-list) → `_data/github_radar.yml` + news-пост

Этот репозиторий = **доставка в Telegram** и более глубокий pipeline (срезы звёзд, SQLite, LLM).
`My-ideas` = **публичный сайт-журнал** с облегчённым радаром на GitHub Actions.

## Локальный / VPS pipeline

См. [DEPLOY.md](./DEPLOY.md).

Кратко:

- `snapshot` — ежедневный срез звёзд и форков
- `publish` / `test` — выпуск топ-12 по росту за сутки
- `listen` — бот + ежедневные срезы и публикации
- `/top` в личном чате или группе — обновить данные и получить топ-12; общий cooldown один час на весь бот

Секреты только в `.env` (см. `.env.example`).
