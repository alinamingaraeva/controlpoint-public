# Резервная копия и восстановление

В комплекте есть [дамп PostgreSQL с учебными данными](evidence/controlpoint-demo.backup). Он создан на отдельной базе с четырьмя вымышленными аккаунтами и шестью поручениями. Пароль, использованный для создания хешей в дампе, сгенерирован случайно и нигде не сохранялся. Экземпляр приложения в деморежиме задаёт для этих аккаунтов локальный пароль из вашего `.env`.

## Как проверить готовую копию

Выполните из папки проекта при запущенном Docker Desktop. При необходимости сначала выполните `python -m controlpoint.setup_demo`.

```powershell
docker compose up -d --build
$restoreDb = 'cp_restore_' + (Get-Date -Format 'yyyyMMddHHmmss')
docker compose cp ./docs/evidence/controlpoint-demo.backup db:/tmp/controlpoint-demo.backup
docker compose exec -T db createdb -U controlpoint $restoreDb
docker compose exec -T db pg_restore -U controlpoint --exit-on-error -d $restoreDb /tmp/controlpoint-demo.backup
docker compose exec -T db psql -U controlpoint -d $restoreDb -c "SELECT id, title, status FROM assignments ORDER BY id;"
docker compose run --rm -d --name controlpoint-restore -p 127.0.0.1:8767:8000 -e PGDATABASE=$restoreDb app
```

Откройте [экземпляр на восстановленной БД](http://127.0.0.1:8767/), войдите руководителем с локальным паролем и убедитесь, что доступны шесть поручений. В карточке «Предоставить отчёт по закупкам» виден исходный результат, статус «На проверке» и история. Для остановки проверочного экземпляра выполните `docker stop controlpoint-restore`. Для новой проверки создайте БД под новым именем. Основное приложение продолжает работать на порту 8765 со своей базой.

## Как создать копию текущей учебной БД

```powershell
docker compose exec -T db pg_dump -U controlpoint -Fc -f /tmp/controlpoint-current.dump controlpoint
docker compose cp db:/tmp/controlpoint-current.dump ./controlpoint-current.dump
```

Для восстановления используйте те же команды с именем нового файла. В комплект сдачи входит отдельная копия с вымышленными данными, которую генерирует `docker compose exec -T app python -m tests.create_demo_backup`. Результат появляется в контейнере `app` по пути `/tmp/controlpoint-demo.backup`.
