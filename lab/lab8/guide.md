# Методичка к ДЗ 8. Копии и кэш

Работа продолжает текущий Boardy: Passport/PKCE, `boardy_laravel`, `boardy_api`, CRUD комментариев и Pub/Sub уже настроены. Не переносите комментарии и не меняйте авторизацию.

## 1. Проверьте исходное состояние

```bash
docker compose up -d
curl -i http://localhost:8080/
curl -i http://localhost:8080/api/health
```

Откройте объявление, выполните CRUD комментария и проверьте WebSocket. Если исходный сценарий сломан, запишите конкретную ошибку в отчёт.

## 2. Вынесите миграции из рабочих копий

Одноразовый `migrate` должен:

1. дождаться MySQL;
2. установить зависимости при необходимости;
3. выполнить `php artisan migrate --force`;
4. выполнить `php artisan db:seed --force`.

Передайте ему те же параметры БД, что PHP. Не добавляйте `|| true`: ошибка миграции должна остановить запуск.

Рабочий `docker-entrypoint.sh` после этого содержит только:

```sh
#!/bin/sh
set -eu
exec "$@"
```

Запуск PHP-копий зависит от `service_completed_successfully` у `migrate`.

## 3. Запустите копии

```bash
docker compose up -d --scale php=2 --scale api=2
docker compose ps
```

В nginx используйте Docker DNS:

```nginx
resolver 127.0.0.11 valid=10s ipv6=off;

upstream laravel_pool {
    zone laravel_pool 64k;
    server php:9000 resolve;
}

upstream fastapi_pool {
    zone fastapi_pool 64k;
    server api:8000 resolve;
}
```

Для GET добавьте ограниченный retry на другую копию. Не повторяйте POST автоматически. Для `/ws` сохраните Upgrade-заголовки и длинный read timeout.

После запуска дождитесь `healthy` всех копий и только затем начинайте проверки или нагрузку.

## 4. Проверьте события

В каждой FastAPI-копии должен быть свой Redis-подписчик. Подключите два WebSocket-клиента к разным копиям и выполните create, update и delete через одну из них.

Ожидаемый результат: оба клиента получили три события. Если это уже работает, дополнительный код не нужен.

## 5. Добавьте кэш

### Laravel

Ключ:

```text
feed:q:<q>:page:<page>
```

Кэшируйте HTML только списка объявлений на 30 секунд. Персональный layout и CSRF остаются динамическими. После CRUD объявления выполните:

```php
Cache::tags(['feed'])->flush();
```

### FastAPI

Ключ:

```text
comments:ad:{ad_id}
```

TTL — 30 секунд. После CRUD удалите ключ объявления; после смены имени пользователя инвалидируйте затронутые списки.

Для обоих сервисов добавьте hit/miss-заголовки и проверьте:

```text
miss → hit → изменение данных → miss со свежим ответом
```

## 6. Отключение кэша для нагрузки

`docker-compose.no-cache.yml`:

```yaml
services:
  php:
    environment:
      FEED_CACHE_ENABLED: "false"
  api:
    environment:
      COMMENTS_CACHE_ENABLED: "false"
```

При `false` код должен обходить чтение и запись кэша. `FLUSHDB` только очищает кэш и не заменяет эти флаги.

Запуск без кэша:

```bash
docker compose -f docker-compose.yml \
  -f docker-compose.no-cache.yml up -d
```

После серии вернитесь к обычному `docker compose up -d`.

## 7. Проверки

### Отказ

1. Остановите одну PHP-копию, повторите GET ленты и проверьте вход.
2. Остановите одну FastAPI-копию, повторите health и список комментариев.
3. Зафиксируйте WebSocket-разрыв и reconnect.
4. Запустите копии и повторите проверку.

Сохраняйте все статусы. Пассивный Docker DNS failover не гарантирует отсутствие 502/504.

### Нагрузка

Для ленты и комментариев на 5 и 15 rps:

```text
1 копия без кэша → 2 без кэша → 2 холодный кэш → 2 тёплый кэш
```

До каждой серии зафиксируйте число копий и состояние кэша. Сохраните фактический rps, время, ошибки, ресурсы и SQL. Меняйте только один фактор за серию.

В отчёте не обещайте zero downtime: вывод делайте по фактическим результатам.
