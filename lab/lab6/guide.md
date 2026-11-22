# Методичка к ДЗ 6. Приборы и калибровка

Эта методичка повторяет занятие 6 и даёт отправные фрагменты конфигурации. Не копируйте их вслепую поверх своих настроек ДЗ 4–5: сохраните существующие журналы, `request_id`, журнал действий, параметры БД и запуск сервисов. Числа на панели и в протоколе получайте только собственными прогонами.

## 1. Схема

```text
./logs ── Alloy ──> Loki ───────────────┐
                                        ├── Grafana :3000 ── панель и оповещения
node exporter ──┐                       │
cAdvisor ───────┼──> Prometheus ────────┘
blackbox ───────┘        │
                         └── пробует nginx/ и nginx/api/health
```

Loki хранит строки журналов. Prometheus хранит числа и сам опрашивает сборщики. Grafana не собирает данные сама: она выполняет запросы к Loki и Prometheus. Nginx уже пишет JSON с полями `request_id`, `uri`, `status` и `request_time`; их используют запросы ниже.

## 2. Сервисы Compose

Добавьте сервисы к существующему `docker-compose.yml`, а не вместо них. Версии соответствуют занятию; при выборе других зафиксируйте совместимую версию и причину в отчёте.

```yaml
  loki:
    image: grafana/loki:3.7.9
    command: -config.file=/etc/loki/local-config.yaml
    volumes:
      - loki-data:/loki
      # При настройке собственного файла Loki добавьте его монтирование :ro.

  alloy:
    image: grafana/alloy:v1.21.2
    command: run --storage.path=/var/lib/alloy/data /etc/alloy/config.alloy
    volumes:
      - ./infra/alloy/config.alloy:/etc/alloy/config.alloy:ro
      - ./logs:/logs:ro
      - alloy-data:/var/lib/alloy/data
    depends_on:
      loki: {condition: service_started}

  prometheus:
    image: prom/prometheus:v3.16.0
    command:
      - --config.file=/etc/prometheus/prometheus.yml
      - --storage.tsdb.retention.time=35d
    volumes:
      - ./infra/prometheus/prometheus.yml:/etc/prometheus/prometheus.yml:ro
      - prometheus-data:/prometheus

  node-exporter:
    image: prom/node-exporter:v1.12.1
    command: [--path.rootfs=/host]
    pid: host
    volumes: [/:/host:ro,rslave]

  cadvisor:
    image: gcr.io/cadvisor/cadvisor:v0.55.1
    volumes:
      - /:/rootfs:ro
      - /var/run:/var/run:ro
      - /sys:/sys:ro
      - /var/lib/docker/:/var/lib/docker:ro

  blackbox:
    image: prom/blackbox-exporter:v0.29.1
    volumes:
      - ./infra/blackbox/blackbox.yml:/etc/blackbox_exporter/config.yml:ro

  grafana:
    image: grafana/grafana:13.2.5
    ports:
      - "127.0.0.1:3000:3000"
    environment:
      GF_SECURITY_ADMIN_PASSWORD: ${GRAFANA_PASSWORD}
    volumes:
      - ./infra/grafana/provisioning:/etc/grafana/provisioning:ro
      - ./infra/grafana/dashboards:/var/lib/grafana/dashboards:ro
      - grafana-data:/var/lib/grafana
    depends_on:
      loki: {condition: service_started}
      prometheus: {condition: service_started}

volumes:
  loki-data:
  alloy-data:
  prometheus-data:
  grafana-data:
```

Если `volumes:` в вашем файле уже есть, добавьте эти четыре тома к нему, а не создавайте второй одноимённый раздел. Не включайте анонимный доступ администратора Grafana. Для Loki настройте хранение журнала `audit` не менее 183 суток; в отчёте приведите действующий параметр и ссылку на документацию используемой версии.

## 3. Alloy

`infra/alloy/config.alloy`:

```hcl
local.file_match "boardy" {
  path_targets = [
    {"__path__" = "/logs/nginx/*.log",           "service" = "nginx"},
    {"__path__" = "/logs/laravel/laravel-*.log", "service" = "laravel"},
    {"__path__" = "/logs/laravel/audit-*.log",   "service" = "audit"},
    {"__path__" = "/logs/api/*.log",             "service" = "api"},
    {"__path__" = "/logs/php-fpm/*.log",         "service" = "php-fpm"},
    {"__path__" = "/logs/mysql/*.log",           "service" = "mysql"},
    {"__path__" = "/logs/redis/*.log",           "service" = "redis"},
  ]
}

loki.source.file "boardy" {
  targets    = local.file_match.boardy.targets
  forward_to = [loki.write.local.receiver]
}

loki.write "local" {
  endpoint { url = "http://loki:3100/loki/api/v1/push" }
}
```

Проверки:

```bash
docker compose up -d loki alloy grafana
# В Grafana → Explore → Loki:
{service=~".+"} |= "<реальный-request-id>"
{service="audit"} |= "ad.created"
```

Если источника нет, проверьте путь в `file_match`, права на файл и `docker compose logs alloy`. Не решайте проблему прав через `chmod 777`.

## 4. Prometheus и blackbox

`infra/blackbox/blackbox.yml`:

```yaml
modules:
  http_2xx:
    prober: http
    timeout: 5s
    http:
      valid_status_codes: [200]
```

`infra/prometheus/prometheus.yml`:

```yaml
global:
  scrape_interval: 15s

scrape_configs:
  - job_name: node
    static_configs: [{targets: ["node-exporter:9100"]}]

  - job_name: cadvisor
    static_configs: [{targets: ["cadvisor:8080"]}]

  - job_name: blackbox
    metrics_path: /probe
    params: {module: [http_2xx]}
    static_configs:
      - targets: ["http://nginx/", "http://nginx/api/health"]
    relabel_configs:
      - source_labels: [__address__]
        target_label: __param_target
      - source_labels: [__param_target]
        target_label: instance
      - target_label: __address__
        replacement: blackbox:9115

  # Отдельная частая проба для учения «выкатка».
  - job_name: blackbox-deploy
    scrape_interval: 1s
    metrics_path: /probe
    params: {module: [http_2xx]}
    static_configs:
      - targets: ["http://nginx/"]
    relabel_configs:
      - source_labels: [__address__]
        target_label: __param_target
      - source_labels: [__param_target]
        target_label: instance
      - target_label: __address__
        replacement: blackbox:9115
```

Проверки:

```bash
docker compose up -d prometheus node-exporter cadvisor blackbox
# Prometheus → Status → Targets: node, cadvisor, blackbox, blackbox-deploy = up.
# Запросы Prometheus:
probe_success{instance="http://nginx/"}
probe_success{instance="http://nginx/api/health"}
```

Обычный опрос раз в 15 секунд не доказывает отсутствие более короткого простоя. Для выкатки используется отдельная проба раз в секунду; это тоже не гарантирует обнаружение любого простоя меньше секунды.

## 5. Grafana файлами

`infra/grafana/provisioning/datasources/sources.yml`:

```yaml
apiVersion: 1
datasources:
  - name: Loki
    uid: loki
    type: loki
    url: http://loki:3100
  - name: Prometheus
    uid: prom
    type: prometheus
    url: http://prometheus:9090
```

`infra/grafana/provisioning/dashboards/boardy.yml`:

```yaml
apiVersion: 1
providers:
  - name: Boardy
    folder: Boardy
    type: file
    options:
      path: /var/lib/grafana/dashboards
```

`infra/grafana/provisioning/alerting/boardy.yml` начинается с группы:

```yaml
apiVersion: 1
groups:
  - name: boardy
    folder: Boardy
    interval: 1m
    rules: []
```

Сначала создайте панель и правила через интерфейс, проверьте запросы, затем экспортируйте их:

- панель — в `infra/grafana/dashboards/boardy.json`;
- правила — в `infra/grafana/provisioning/alerting/boardy.yml`;
- контактную точку — в `infra/grafana/provisioning/alerting/contactpoints.yml`, заменив секреты ссылками на переменные окружения Grafana.

При экспорте панели не включайте «Export for sharing externally»: иначе постоянные `uid` источников могут быть заменены внешними переменными. После экспорта проверьте, что панель ссылается на `loki` и `prom`.

## 6. Запросы для восьми правил

Ниже — основа запросов. Проверьте имена полей в своём JSON-журнале и поведение на пустом окне. Для долей порог `1 %` записывается как `0.01`.

| Правило | Запрос A | Порог и выдержка |
|---|---|---|
| 1. Лента | `max(quantile_over_time(0.95, {service="nginx"} \| json \| uri="/" \| unwrap request_time [5m]))` | `> 0.5`, 5 мин |
| 2. Страницы | `max(quantile_over_time(0.95, {service="nginx"} \| json \| uri!~"/api/ws.*" \| unwrap request_time [5m]))` | `> 1`, 5 мин |
| 3. Уведомления | `max(quantile_over_time(0.95, {service="api"} \|= "notification_sent" \| regexp "delay=(?P<delay>[0-9.]+)" \| unwrap delay [1h]))` | `> 5`, 5 мин |
| 4. Ошибки 5xx | `sum(count_over_time({service="nginx"} \| json \| status >= 500 [5m])) / sum(count_over_time({service="nginx"} \| json [5m]))` | `> 0.01`, 5 мин |
| 5. Процессор | `1 - avg(rate(node_cpu_seconds_total{mode="idle"}[5m]))` | `> 0.7`, 10 мин |
| 6. Память | `1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes` | `> 0.7`, 10 мин |
| 7. Сайт недоступен | `min(probe_success{job="blackbox"})` | `< 1`, 1 мин; проверьте полное время до сообщения |
| 8. E-mail в журналах | `sum(count_over_time({service=~".+"} \|~ "[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}" [10m]))` | `> 0`, без выдержки |

В Grafana добавьте сведение `Last` и условие `C`, выберите постоянный источник по `uid`, задайте окно и оповещение о восстановлении. Название правила должно объяснять нарушение без открытия запроса.

Дополнительные показатели панели:

```text
Готовность за 30 суток:
avg_over_time(probe_success{instance="http://nginx/"}[30d])

Неудачные пробы выкатки за 10 минут:
count_over_time((probe_success{job="blackbox-deploy"} == 0)[10m])

Созданные объявления за сутки:
sum(count_over_time({service="audit"} |= "ad.created" [1d]))

Путь запроса — панель Logs с переменной request_id:
{service=~".+"} |= "$request_id"
```

Для отказоустойчивости сделайте две доли ошибок: запросы API (`uri=~"/api/.*"`) и остальные (`uri!~"/api/.*"`). Деление на пустое окно и отсутствие данных не считайте нулевой ошибкой: опишите выбранное поведение правила.

## 7. Как записывать доказательство

Для каждого из 12 требований пройдите одинаковый путь:

1. **Формула → запрос:** какая мера, объект и фильтр.
2. **Цель и предел → норма и оповещение:** откуда взяты числа.
3. **Требования к прибору:** окно, перцентиль, частота, задержка, хранение.
4. **Калибровка:** какое известное воздействие подано и что показал прибор.
5. **Проверка учением:** поймал ли нарушение, вовремя ли, снялось ли оповещение.

Пример строки протокола без заранее придуманного результата:

```text
ФТ-1.1-Н1 · p95 request_time, uri="/", окно 5m.
Прогон: версия / данные / нагрузка / начало / конец / число запросов / ошибки.
Ожидание: p95 ≤ 0,3 с; при > 0,5 с в течение 5m — оповещение.
Факт: ___ с; оповещение через ___; восстановление через ___.
Доказательство: evidence/___.
Вывод: закрыто / не закрыто; причина: ___.
```

Финальная проверка — новый клон проекта, а не удаление томов рабочего стенда. Скопируйте туда только `.env`, выполните `docker compose up -d --build` и убедитесь, что Boardy, источники, панель, правила и контактная точка восстановились без ручного импорта.
