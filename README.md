# Короткий отчёт по Instagram и рекламе → Telegram

Раз в 3 дня в 09:00 по Киеву бот собирает данные Instagram-аккаунта и рекламного кабинета через
официальные API Meta и отправляет короткий отчёт в рабочий Telegram-чат. В чате по команде `/report`
можно получить отчёт сразу. Бот ничего не меняет в кампаниях: у него только права на чтение.

## Как это устроено

Всё работает на вашем сервере. Токены хранятся только там, в файлах, доступных одному служебному
пользователю. Входящие порты не нужны: бот сам опрашивает Telegram.

| Часть | Что делает |
|---|---|
| `report/` (Python) | Собирает цифры из Meta, считает сравнение и предупреждения, отправляет в Telegram |
| `ig-report@report1.timer`, `ig-report@report2.timer` | Запускают отчёты в 09:05 по Киеву (и в 13:05 на случай, если утром сервер был выключен). Скрипт сам следит, чтобы между плановыми отчётами было 3 дня |
| `ig-report-bot.service` | Слушает команды `/report` и `/chatid` в чате |
| `/etc/instagram-report/report1.env`, `report2.env` | Токены и ID кабинетов (права 640, владелец root, группа igreport) |
| `/var/lib/instagram-report/` | История отчётов для сравнения «за 3 дн.» и журнал запусков |

| Отчёт | Instagram | Кабинет | Валюта | Бот |
|---|---|---|---|---|
| `report1` | `17841478636477289` | `1508132533752052` | грн | @VeryVery_instagram_report_bot |
| `report2` | `17841467401992986` | `401787622370587` | € | @Buro_Report_bot |

## Установка на сервер

Нужен сервер на Ubuntu 20.04+ или Debian 11+ и вход по SSH с правами sudo.

### 1. Доступ сервера к репозиторию (ключ только для чтения)
```bash
sudo ssh-keygen -t ed25519 -N "" -f /root/.ssh/instagram_report
sudo cat /root/.ssh/instagram_report.pub
```
Скопируйте выведенную строку → GitHub → репозиторий → **Settings → Deploy keys → Add deploy key**.
Title: `server`, галочку **Allow write access** не ставить → **Add key**.

### 2. Скачать код и установить
```bash
sudo apt-get update && sudo apt-get install -y git
sudo GIT_SSH_COMMAND="ssh -i /root/.ssh/instagram_report -o StrictHostKeyChecking=accept-new" \
  git clone git@github.com:ira-sketch/instagram-report.git /opt/instagram-report
sudo git -C /opt/instagram-report config core.sshCommand "ssh -i /root/.ssh/instagram_report"
sudo bash /opt/instagram-report/deploy/install.sh
```

### 3. Вписать токены
```bash
sudo nano /etc/instagram-report/report1.env
sudo nano /etc/instagram-report/report2.env
```
В каждом файле заполните `META_TOKEN=` и `TG_BOT_TOKEN=` (после знака «=», без пробелов и кавычек).
Сохранить в nano: **Ctrl+O**, Enter, выйти: **Ctrl+X**.

### 4. Проверить и включить
```bash
sudo bash /opt/instagram-report/deploy/run.sh report1 test    # отчёт на экране, в чат не уходит
sudo bash /opt/instagram-report/deploy/run.sh report2 test
sudo bash /opt/instagram-report/deploy/run.sh report1 manual  # отправить в чат
sudo systemctl restart ig-report-bot                          # включить /report
systemctl list-timers 'ig-report*'                            # когда следующий плановый отчёт
```

### Полезные команды
| Что | Команда |
|---|---|
| Журнал отчёта | `journalctl -u ig-report@report1 -n 100` |
| Журнал бота /report | `journalctl -u ig-report-bot -n 100` |
| Обновить код после изменений в GitHub | `sudo bash /opt/instagram-report/deploy/update.sh` |
| Поменять токен | `sudo nano /etc/instagram-report/report1.env`, затем `sudo systemctl restart ig-report-bot` |

### Безопасность
- Отчёты работают от служебного пользователя `igreport` без права входа; systemd запрещает ему
  писать куда-либо, кроме `/var/lib/instagram-report`.
- Токены лежат только в `/etc/instagram-report/*.env`, их нет ни в GitHub, ни в журналах.
- Ключ доступа к GitHub только читает репозиторий.
- Входящие порты боту не нужны. На сервере можно оставить открытым только SSH:
  `sudo ufw allow OpenSSH && sudo ufw enable`.
- Если раньше вы заводили секреты в GitHub (Settings → Secrets → Actions), удалите их: они больше не нужны.
- Токен Meta только читает статистику. Если он утёк, выпустите новый у системного пользователя
  и отзовите старый.

### Типы действий Meta
Если переходы в профиль или подписчики по рекламе показаны как «н/д», посмотрите строку «Типы действий
в рекламе» в выводе `run.sh … test` и впишите нужные в env-файл: `PROFILE_VISIT_ACTIONS=…`,
`FOLLOW_ACTIONS=…` (через запятую).

Инструкция по выпуску токена Meta — в отдельном документе.
Папка `worker/` (Cloudflare) и workflows в `.github/` больше не нужны для работы: расписание
и `/report` теперь на сервере.


## Тижневі та місячний звіти «картинка + висновки»

Раніше їх робили заплановані завдання Claude на комп'ютері (папка `test meta`, скрипт `send_report.ps1`).
Тепер усе працює на сервері, комп'ютер не потрібен.

| Звіт | Коли | Налаштування |
|---|---|---|
| Тижневий Redko Buro | пн 08:45 за Берліном (запасний запуск 13:45) | `/etc/instagram-report/weekly-buro.env` |
| Тижневий Veryvery | пн 09:05 за Берліном (запасний 14:05) | `/etc/instagram-report/weekly-veryvery.env` |
| Місячний Veryvery «план / факт» | 1-го числа о 10:07 за Берліном (запасний 15:07) | `/etc/instagram-report/weekly-veryvery.env` |

Як працює (`weekly/`): цифри з Meta API → таблиця-картинка (той самий `render_report.py`, що був на
комп'ютері) → висновки пише API Claude → у групу йде картинка, потім текст. План Veryvery читається з
`Content Plan VeryVery.xlsx` на Google Drive (файл має бути відкритий для перегляду за посиланням).
Якщо API Claude недоступний, звіт усе одно йде, з короткими автоматичними висновками.
Запасний запуск нічого не дублює: звіт за один тиждень/місяць надсилається один раз.

У env-файлах потрібно вписати: `META_TOKEN`, `TG_BOT_TOKEN`, `TG_CHAT_ID`, `ANTHROPIC_API_KEY`
(ключ з console.anthropic.com → API keys).

```bash
sudo nano /etc/instagram-report/weekly-buro.env
sudo nano /etc/instagram-report/weekly-veryvery.env
sudo bash /opt/instagram-report/deploy/run-weekly.sh buro weekly test        # картинка і текст без відправки
sudo bash /opt/instagram-report/deploy/run-weekly.sh veryvery weekly test
sudo bash /opt/instagram-report/deploy/run-weekly.sh veryvery monthly test
sudo systemctl enable --now weekly-report@weekly-buro.timer weekly-report@weekly-veryvery.timer weekly-report@monthly-veryvery.timer
systemctl list-timers 'weekly-report*'
```
Результат тестового запуску: `/var/lib/instagram-report/out/<buro|veryvery>/`.
Журнал: `journalctl -u weekly-report@weekly-buro -n 100`.
Надіслати звіт зараз: `sudo bash /opt/instagram-report/deploy/run-weekly.sh buro weekly manual`.

## Ліди з лід-форм Meta → Telegram

Кожні 5 хвилин сервер перевіряє лід-форми Сторінки Red&Ko Buro - En і кожен новий лід надсилає
окремим повідомленням у групу лідів через @RedKoLeads_bot з тегом @dariaissance (ім'я, email,
телефон, відповіді з форми, кампанія, час за Берліном). Кожен лід надсилається один раз.
CRM лишається основним місцем для лідів, Telegram — дубль. Якщо токен Meta перестав працювати,
у групу прийде попередження (не частіше ніж раз на 12 годин).

Токену системного користувача потрібні доступ до Сторінки з дозволом «Ліди» і дозвіл
`leads_retrieval` (а також `pages_show_list`, `pages_read_engagement`, `pages_manage_ads`).

```bash
sudo bash /opt/instagram-report/deploy/update.sh                 # створить /etc/instagram-report/leads-buro.env
sudo nano /etc/instagram-report/leads-buro.env                   # META_TOKEN, TG_BOT_TOKEN, TG_CHAT_ID
sudo bash /opt/instagram-report/deploy/run-leads.sh buro test    # показати нові ліди, без відправки
sudo systemctl enable --now leads-forwarder@buro.timer
systemctl list-timers 'leads-forwarder*'
```
Журнал: `journalctl -u leads-forwarder@buro -n 50`.

## Как считаются цифры

- **Сравнение с прошлым отчётом**: у подписчиков, показов, взаимодействий и у каждой рекламы
  показано, сколько прибавилось с прошлого планового отчёта («за 3 дн. +42»). В первом отчёте
  этого нет — сравнивать ещё не с чем.

- **Период**: с 1-го числа по вчерашний день. 1-го числа приходит отчёт за весь прошлый месяц.
  2-го и 3-го числа в отчёт добавляется строка «Итоги за <прошлый месяц>».
- **Охваты аккаунта** уникальные, поэтому их нельзя складывать по дням. Рядом показан охват
  за последние 3 дня и его изменение к предыдущим 3 дням: накопленный охват почти всегда растёт,
  и сравнивать его с прошлым отчётом бессмысленно. API отдаёт охват максимум за 30 дней, поэтому
  в 31-дневном месяце итог помечен «≈».
- **Подписчики**: сколько всего и нетто-прирост с начала месяца (подписки минус отписки).
- **Реклама**: охваты, показы, частота, переходы, подписчики и расход — за весь срок работы
  объявления. Расход за текущий месяц показан отдельно, если отличается. Если у объявления меньше
  3 дней работы, в отчёте стоит пометка «рано оценивать».
- **Предупреждения**:
  - охваты за 3 дня упали более чем на 25 %;
  - частота выше 3 (только у активной рекламы);
  - стоимость подписчика между прошлым и текущим отчётом выросла более чем на 30 %
    к стоимости на момент прошлого отчёта;
  - расход отстаёт от равномерного графика бюджета более чем на 20 % (только если задан план).

**План (необязательно).** Если позже появится план, заведите Google-таблицу с колонками «Месяц»,
«Подписчики», «Охваты», «Бюджет», откройте доступ по ссылке и укажите ссылку вида
`https://docs.google.com/spreadsheets/d/<ID>/export?format=csv` в переменной `PLAN_CSV_URL`.
В отчёте появятся строки план/факт и остаток бюджета.

## Надёжность
- При ошибке бот сразу пишет в чат. Потом делает до 3 повторов с паузой 15 минут
  и сообщает в чат, если все попытки не удались.
- Если токен истёк или отозван, повторов нет: бот сразу присылает инструкцию, что обновить.
- Журнал каждого запуска хранится в `/var/lib/instagram-report/history-*.json` (раздел `runs`) и в `journalctl`.

## Локальная проверка
```
pip install -r requirements.txt pytest
python -m pytest -q
META_TOKEN=... python -m report.main --mode test
```
