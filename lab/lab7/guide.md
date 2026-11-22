# Методичка к ДЗ 7. Трассировка Laravel и FastAPI

Методичка повторяет занятие 7. Фрагменты нужно встроить в свой проект, сохранив текущие маршруты, фильтры, пагинацию, настройки БД, файловые журналы и `request_id`. Все названия и длительности операций в отчёте должны происходить из собственных трасс.

## 1. Сначала карта, потом инструмент

Основной сценарий:

```text
Браузер ── GET / ──> nginx ── FastCGI ──> Laravel ──> MySQL
                                            │
                                            └── Blade ──> HTML
```

Отдельный сценарий:

```text
curl ── GET /api/feed ──> nginx ──> FastAPI ──> MySQL ──> JSON
```

Laravel в этой версии не вызывает `/api/feed`. Общий MySQL не делает эти HTTP-запросы одной трассой.

Команды для первичного обследования Laravel:

```bash
docker compose exec php php artisan route:list -vv --except-vendor
# Если Telescope ещё не установлен, только для локального окружения:
docker compose exec php composer require laravel/telescope --dev
docker compose exec php php artisan telescope:install
docker compose exec php php artisan migrate
```

После `GET /` откройте `http://localhost:8080/telescope`, найдите Requests и связанные Queries. Запишите маршрут, контроллер, SQL и границы измерения. Telescope показывает контекст Laravel, но не создаёт общую трассу Laravel и FastAPI.

## 2. Jaeger

Добавьте в `services` существующего Compose:

```yaml
  jaeger:
    image: cr.jaegertracing.io/jaegertracing/jaeger:2.23.0
    ports:
      - "127.0.0.1:16686:16686"
```

Запуск и интерфейс:

```bash
docker compose up -d jaeger
# http://localhost:16686
```

Этот демонстрационный all-in-one хранит трассы в памяти: перезапуск Jaeger удаляет их. Для долгого хранения нужна отдельная конфигурация, в это ДЗ она не входит. Пустой интерфейс сразу после запуска нормален: приложения ещё не отправили spans.

## 3. Расширение и пакеты PHP

В `services/php/Dockerfile` добавьте установку расширения, сохранив остальные инструкции:

```dockerfile
RUN pecl install opentelemetry \
    && docker-php-ext-enable opentelemetry
```

Пересоберите PHP **до включения `OTEL_PHP_AUTOLOAD_ENABLED`**, затем установите пакеты:

```bash
docker compose up -d --build php
docker compose exec php composer require --no-interaction \
  open-telemetry/sdk:1.16.1 \
  open-telemetry/exporter-otlp:1.5.0 \
  open-telemetry/opentelemetry-auto-laravel:1.10.0 \
  open-telemetry/opentelemetry-auto-pdo:0.6.0 \
  guzzlehttp/guzzle:^7.0
```

Если вы выбираете другие совместимые версии, зафиксируйте их в `composer.json` и `composer.lock`. Проверка:

```bash
docker compose exec php php --ri opentelemetry
docker compose exec php composer show | grep open-telemetry
```

Добавьте к **существующему** `services.php.environment`:

```yaml
      OTEL_PHP_AUTOLOAD_ENABLED: "true"
      OTEL_SERVICE_NAME: boardy-web
      OTEL_TRACES_EXPORTER: otlp
      OTEL_EXPORTER_OTLP_PROTOCOL: http/protobuf
      OTEL_EXPORTER_OTLP_ENDPOINT: http://jaeger:4318
      OTEL_METRICS_EXPORTER: none
      OTEL_LOGS_EXPORTER: none
      OTEL_TRACES_SAMPLER: always_on
      OTEL_PROPAGATORS: tracecontext,baggage
```

`OTEL_EXPORTER_OTLP_ENDPOINT` здесь базовый: exporter сам добавляет `/v1/traces`. Не дописывайте этот путь в переменную второй раз.

Проверьте конфигурацию PHP-FPM pool. Если workers не получают переменные окружения, в секции `[www]` монтируемого `infra/php/zz-logs.conf` должно быть:

```ini
clear_env = no
```

После изменений:

```bash
docker compose up -d --force-recreate php
curl -sS -o /dev/null http://localhost:8080/
```

В Jaeger выберите `Service: boardy-web`, `Lookback: Last 15 minutes`, нажмите Find Traces. Сверьте HTTP-операцию и PDO/SQL с картой и Telescope. Nginx и браузер отдельно не инструментированы, поэтому их spans здесь не обещаются.

## 4. Собственные spans Laravel

В `App\Http\Controllers\AdController` добавьте импорты:

```php
use Illuminate\Support\Facades\Log;
use OpenTelemetry\API\Globals;
use OpenTelemetry\API\Trace\StatusCode;
```

Получение `$ads` должно сохранить текущие `with([...])`, фильтр `q`, `latest()`, `paginate(10)` и `withQueryString()`. Оберните существующее выражение, не заменяя его многоточием:

```php
$tracer = Globals::tracerProvider()->getTracer('boardy.web');

$load = $tracer->spanBuilder('feed.load')->startSpan();
$loadScope = $load->activate();
try {
    $ads = Ad::with(['user', 'category'])
        ->when($request->q, function ($query) use ($request) {
            $query->where('title', 'like', "%{$request->q}%")
                ->orWhere('description', 'like', "%{$request->q}%");
        })
        ->latest()
        ->paginate(10)
        ->withQueryString();
} catch (\Throwable $error) {
    $load->recordException($error);
    $load->setStatus(StatusCode::STATUS_ERROR);
    throw $error;
} finally {
    $loadScope->detach();
    $load->end();
}
```

Для рендеринга используйте тот же шаблон с активацией, `catch` и `finally`:

```php
$render = $tracer->spanBuilder('feed.render')->startSpan();
$renderScope = $render->activate();
try {
    $html = view('feed', compact('ads'))->render();
    Log::info('feed.rendered', [
        'trace_id' => $render->getContext()->getTraceId(),
        'span_id' => $render->getContext()->getSpanId(),
    ]);
} catch (\Throwable $error) {
    $render->recordException($error);
    $render->setStatus(StatusCode::STATUS_ERROR);
    throw $error;
} finally {
    $renderScope->detach();
    $render->end();
}

return response($html);
```

Можно вынести повторяющийся шаблон в небольшой внутренний помощник, но сначала докажите трассу на простом варианте. `view(...)` создаёт объект View, а `render()` фактически выполняет шаблон: это разные границы.

Проверка:

1. Выполните `GET /` с фильтром и без него.
2. Найдите свежую трассу `boardy-web`.
3. Найдите `feed.load`, `feed.render`, SQL и вложенность.
4. Возьмите `trace_id` из `feed.rendered` в `logs/laravel/laravel-*.log` и откройте `http://localhost:16686/trace/<trace_id>`.
5. Убедитесь, что прежний `request_id` остался в журнале.

## 5. FastAPI

Добавьте в `services/api/requirements.txt` согласованный набор версий, проверенный при подготовке эталона:

```text
opentelemetry-distro==0.61b0
opentelemetry-exporter-otlp-proto-http==1.40.0
opentelemetry-instrumentation-fastapi==0.61b0
opentelemetry-instrumentation-pymysql==0.61b0
```

К существующему `services.api.environment` добавьте:

```yaml
      OTEL_SERVICE_NAME: boardy-api
      OTEL_TRACES_EXPORTER: otlp
      OTEL_EXPORTER_OTLP_PROTOCOL: http/protobuf
      OTEL_EXPORTER_OTLP_ENDPOINT: http://jaeger:4318
      OTEL_METRICS_EXPORTER: none
      OTEL_LOGS_EXPORTER: none
      OTEL_TRACES_SAMPLER: always_on
      OTEL_PROPAGATORS: tracecontext,baggage
      OTEL_PYTHON_LOG_AUTO_INSTRUMENTATION: "false"
```

Измените только способ запуска, сохранив `--log-config`:

```yaml
    command: >-
      opentelemetry-instrument uvicorn app.main:app
      --host 0.0.0.0 --port 8000
      --log-config /etc/api/logging.json
```

В `services/api/app/main.py` на уровне модуля:

```python
from opentelemetry import trace

tracer = trace.get_tracer("boardy.api")
```

Внутри существующего `feed()` разметьте операции, не меняя порядок подключения, SQL, получения и закрытия:

```python
current = trace.get_current_span()
current.set_attribute("app.request_id", request_id.get())

with tracer.start_as_current_span("db.connect"):
    db = get_connection()
try:
    with db.cursor() as cur:
        cur.execute("SELECT id, title, price FROM ads ORDER BY id DESC LIMIT 20")
        with tracer.start_as_current_span("db.fetch"):
            rows = cur.fetchall()
finally:
    db.close()

context = current.get_span_context()
logger.info(
    "feed.completed size=%d trace_id=%032x span_id=%016x",
    len(rows), context.trace_id, context.span_id,
)
return {"items": rows}
```

Используйте существующие имена `logger`, `request_id` и `get_connection` своего проекта. Если текущий span ещё не создался автоматически, сначала исправьте запуск через `opentelemetry-instrument`, а не подменяйте его случайным идентификатором.

Запуск и проверка:

```bash
docker compose up -d --build api
docker compose exec api python -m pip check
curl -sS http://localhost:8080/api/feed
```

В Jaeger выберите `boardy-api`, Operation: All. Найдите HTTP, SQL, `db.connect` и `db.fetch`. Проверьте `feed.completed` в `logs/api/app.log`. PyMySQL может буферизовать результат во время `execute`, поэтому `db.fetch` не обязан содержать всё сетевое чтение.

## 6. Проверка известной задержкой

Сначала сохраните исходные трассы. Затем в каждом сервисе временно создайте дочерний `calibration.delay` внутри уже существующего родительского span.

PHP — тело операции:

```php
usleep(200000);
```

Python — тело операции:

```python
time.sleep(0.2)
```

Для PHP используйте тот же шаблон `startSpan → activate → try/catch/finally → end`; для Python — `with tracer.start_as_current_span("calibration.delay")`. Запишите фактическую длительность нового span и родителя. После проверки удалите весь временный код, пересоберите / перезапустите сервис и повторите запрос.

Перед сдачей:

```bash
git diff --check
git grep -n 'calibration.delay\|usleep(200000)\|time.sleep(0.2)' -- services || true
```

Пустой результат последней команды означает, что тестовая задержка удалена. Не удаляйте другие задержки проекта этой командой автоматически.

## 7. ПМИ, протокол и покрытие

До прогона заполните условия:

```text
Сценарий и требование: ___
Версия кода и конфигурации: ___
Данные и их объём: ___
Нагрузка и число повторов: ___
Прогрев: ___
Показатель и способ расчёта: ___
Область проверки покрытия: ___
Начало / конец: ___
```

После прогона заполните фактические значения, ошибки, пропуски, сырые файлы и `trace_id`. Пример экспорта трассы:

```bash
curl -sS "http://localhost:16686/api/traces/<trace_id>" \
  -o lab/lab7/evidence/laravel-<trace_id>.json
```

Перед сохранением проверьте JSON на отсутствие персональных данных и секретов. Для контролируемой проверки покрытия выполните не менее 20 запросов к каждому сценарию, сохраните их время и идентификаторы, затем сопоставьте с корневыми трассами. Отдельно запишите непокрытые сценарии и ветви ошибок: 20 успешных запросов не доказывают покрытие всей системы.

Итоговый вывод по каждому требованию:

```text
Наблюдение: ___
Гипотеза: ___
Проверка, способная отличить её от других причин: ___
Фактический результат: ___
Требование: закрыто / не закрыто / данных недостаточно.
Что из полученных данных установить нельзя: ___
```

Одна трасса объясняет один случай. Выполнение НФТ доказывается согласованным повторяемым прогоном и протоколом.
