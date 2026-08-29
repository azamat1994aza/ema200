# EMA200 screener → Telegram

Каждый будний день в **22:00 UTC** (после закрытия рынка США) GitHub Actions
запускает `screener.py`, который:

1. берёт список компаний **S&P 500**;
2. по каждой тянет ~1 год дневных баров с Yahoo Finance (хосты query1/query2, ретраи с бэкоффом);
3. считает **EMA(200)** и **RSI(14, Wilder)**;
4. оставляет тикеры, где `|цена − EMA200| / EMA200 ≤ 1%` **и** `RSI(14) < 50`;
5. шлёт список в Telegram (чат `449193538`).

## Разовая настройка

1. Создать репозиторий на GitHub (private подойдёт) и залить в него эти файлы:

   ```bash
   cd "ema200-screener"
   git init
   git add .
   git commit -m "EMA200 screener"
   git branch -M main
   git remote add origin https://github.com/<ВЫ>/ema200-screener.git
   git push -u origin main
   ```

2. В репозитории: **Settings → Secrets and variables → Actions → New repository secret**
   - Name: `TG_TOKEN`
   - Value: токен бота от @BotFather

3. Вкладка **Actions** → workflow **«EMA200 screener»** → **Run workflow** — проверить руками.
   Дальше крутится по расписанию само.

## Настройки (env в `.github/workflows/daily.yml`)

| Переменная   | Смысл                                   | По умолчанию |
|--------------|-----------------------------------------|--------------|
| `PROXIMITY`  | макс. отклонение от EMA200 (доля)        | `0.01` (1%)  |
| `RSI_MAX`    | верхняя граница RSI                      | `50`         |
| `RSI_FILTER` | `1` — фильтр по RSI вкл, `0` — выкл      | `1`          |
| `TG_CHAT`    | chat_id получателя                       | `449193538`  |

Сменить расписание — поле `cron` в том же файле (время в UTC).

## Локальный запуск

```bash
pip install pandas
TG_TOKEN=xxx TG_CHAT=449193538 python screener.py
```

Без `TG_TOKEN` / `TG_CHAT` результат просто печатается в консоль.
