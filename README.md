# Github_repo_news

Weekly / daily **practical GitHub digest** for Telegram: snapshots, filters, ranking, optional LLM commentary.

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

- `snapshot` — срез звёзд
- `publish` / `test` — выпуск дайджеста
- `listen` — бот + планировщик

Секреты только в `.env` (см. `env (7).example`).
