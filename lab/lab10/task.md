# ДЗ 10. RabbitMQ: надёжная доставка событий Boardy

> **Срок:** 21.12.2026, 12:37 (Екатеринбург) · **Сдача:** Pull request `lab10` → `main`, в описании `Closes #<номер задачи>`

## Цель

Перевести события Boardy с Redis Pub/Sub на RabbitMQ и доказать доставку при обычной работе и отказах.

**Redis остаётся кэшем.** MySQL остаётся основным хранилищем. Меняется только транспорт событий.

Рабочая модель — **at-least-once + идемпотентность**, а не exactly-once.

**Этот вариант проверен на стенде:** E2E 15/15 после внедрения и после повторного deploy, дубли, отключение consumers, перезапуск RabbitMQ и DLQ — 4/4. Ограничения перечислены ниже.

## Перед началом

- Boardy из ДЗ 9 работает в `k3d-boardy-lab9`: две реплики PHP, FastAPI и nginx, JWT, CRUD, WebSocket и кэш.
- Кластер не пересоздаём. Бизнес-логику, JWT и права владельца не переписываем.
- Методичка: `lab/lab10/Методичка — RabbitMQ, запуск и проверка (Шадрин Д.Б.).docx`.
- Все новые и изменённые файлы приведены в методичке полными листингами с пояснениями.
- Работа выполняется из корня репозитория без `sudo`.
- Команды и учения выполняйте на учебных данных. Не повторяйте POST после неизвестного результата.

## 1. Зафиксировать исходное состояние

```bash
kubectl config use-context k3d-boardy-lab9
kubectl -n boardy get pods -o wide
mkdir -p lab/lab10/evidence
node lab/lab9/e2e.mjs lab/lab10/evidence/e2e-before-rabbit.json
```

Ожидается E2E 15/15. Если исходный сценарий не работает, сохраните ошибку и не маскируйте её RabbitMQ.

## 2. Запустить RabbitMQ в Kubernetes

Примените конфигурацию из комплекта:

```bash
kubectl apply -f lab/lab9/k8s/00-config.yaml
kubectl apply -f lab/lab9/k8s/50-rabbitmq.yaml
kubectl -n boardy rollout status deployment/rabbitmq --timeout=180s
kubectl -n boardy get pvc rabbitmq-data
kubectl -n boardy exec deploy/rabbitmq -- rabbitmq-diagnostics -q ping
```

Ожидаются RabbitMQ `1/1`, PVC `Bound`, успешный ping.

В манифесте обязательны:

- `hostname: rabbitmq` — иначе новый Pod создаёт другой пустой каталог данных на том же PVC;
- durable-хранилище RabbitMQ;
- Service `5672` для AMQP и `15672` для management API;
- одна реплика и `Recreate`.

Не масштабируйте RabbitMQ как stateless-приложение.

## 3. Подключить издателей и consumers

Используйте файлы комплекта:

- `services/php/app/Support/RabbitMQ.php`;
- `services/php/bin/publish-rabbit-event.php`;
- `services/api/app/rabbitmq.py`;
- `services/api/app/tasks.py`;
- обновлённые обработчики Laravel и FastAPI.

Должны быть настроены:

- durable `boardy.events` и `boardy.dlx`;
- persistent messages (`delivery_mode=2`);
- publisher confirms;
- отдельная `boardy.api.events.<hostname>` на каждую API-реплику;
- отдельная `boardy.api.dlq.<hostname>` с DLX routing key, равным `consumer_id`;
- ack после обработки и записи `(event_id, consumer_id)`;
- первые две ошибки — `nack(requeue=True)`, третья — `nack(requeue=False)`.

Не создавайте очереди вручную через management UI. Их объявляет код.

Соберите и разверните:

```bash
bash lab/lab9/build.sh
bash lab/lab9/deploy.sh
```

## 4. Проверить consumers и базовый сценарий

Для каждой API-реплики найдите `rabbit.consumer_started`:

```bash
for pod in $(kubectl -n boardy get pods -l app=api -o name); do
  echo "=== $pod ==="
  kubectl -n boardy logs "$pod" --tail=500 | \
    python3 -c 'import sys; print("".join(x for x in sys.stdin if "rabbit.consumer" in x))'
done
```

Проверьте очереди:

```bash
kubectl -n boardy exec deploy/rabbitmq -- sh -c \
  'rabbitmqadmin -u "$RABBITMQ_DEFAULT_USER" -p "$RABBITMQ_DEFAULT_PASS" queues list --columns name,message_count,consumer_count --table-style psql' \
  | tee lab/lab10/evidence/queues-initial.txt
```

У текущих очередей должно быть `consumer_count=1`.

Выполните E2E дважды:

```bash
node lab/lab9/e2e.mjs lab/lab10/evidence/e2e-rabbit-1.json
node lab/lab9/e2e.mjs lab/lab10/evidence/e2e-rabbit-2.json
```

Ожидается 15/15 оба раза: JWT, права, CRUD, кэш и WebSocket на двух репликах не пострадали.

## 5. Провести обязательные учения

Запустите проверку из комплекта:

```bash
python3 lab/lab10/verify_rabbit.py
```

Она сохраняет `lab/lab10/evidence/rabbit-failover-current.json` и проверяет четыре сценария:

| Учение | Ожидание |
|---|---|
| Один `event_id` публикуется дважды | По одной обработке на каждую реплику; `rabbit.duplicate_skipped` |
| API снято перед публикацией | В durable-очередях `consumer_count=0`, `message_count=1` |
| RabbitMQ перезапускается | Те же очереди и сообщения сохраняются после Ready |
| Poison message | После трёх попыток по одному сообщению в DLQ каждой реплики |

Ожидается **4/4**, `passed: true`. Подробные ручные команды каждого учения находятся в методичке.

После учения убедитесь, что API снова имеет две реплики и два работающих consumer. Старые очереди удалённых Pod не считаются автоматически перенесёнными на новые Pod.

## 6. Повторить deploy и финальный E2E

```bash
bash lab/lab9/deploy.sh
node lab/lab9/e2e.mjs lab/lab10/evidence/e2e-final.json
```

Ожидается 15/15 без ручной настройки через UI.

## 7. Оформить отчёт и ADR

В `lab/lab10/report.md` заполните:

**требование → решение → проверка → фактический результат → статус → ограничение.**

Статусы: `подтверждено`, `не подтверждено`, `недостаточно данных`. Не удаляйте неуспешные серии.

В `docs/adr/ADR-010-rabbitmq.md` опишите:

- почему выбран RabbitMQ;
- почему Redis остаётся кэшем;
- почему выбраны отдельные очереди реплик;
- почему at-least-once вместо обещания exactly-once;
- цену решения и ограничения.

Обязательно укажите ограничения:

- нет transactional outbox между MySQL и RabbitMQ;
- возможен повтор WebSocket между эффектом и записью дедупликации;
- старые per-pod очереди не переносятся автоматически и требуют политики очистки;
- счётчик попыток в памяти сбрасывается при перезапуске consumer;
- одна RabbitMQ-копия и один PVC не являются отказоустойчивым кластером или backup.

## Что сдать

| Что | Где |
|---|---|
| Манифест RabbitMQ и конфигурация | `lab/lab9/k8s/50-rabbitmq.yaml`, `00-config.yaml` |
| Издатели, consumers и дедупликация | `services/php/`, `services/api/` |
| Проверка четырёх отказов | `lab/lab10/verify_rabbit.py` |
| E2E, очереди и отказы | `lab/lab10/evidence/` |
| Таблица НФТ и ограничения | `lab/lab10/report.md` |
| Обоснование решения | `docs/adr/ADR-010-rabbitmq.md` |

## Критерии приёмки

| # | Критерий | Баллы |
|---|---|---|
| 1 | RabbitMQ в Kubernetes: PVC, стабильный hostname, Service и конфигурация | 20 |
| 2 | Издатели, consumers, confirms, per-pod queues, ack и дедупликация | 25 |
| 3 | Два E2E по 15/15 и отсутствие регрессий | 20 |
| 4 | Четыре обязательных учения с evidence 4/4 | 25 |
| 5 | Повторный deploy, отчёт и ADR | 10 |
| | **Итого** | **100** |

**Не принимается:** только запущенный RabbitMQ; ручная настройка через UI; скрытые ошибки; выдуманные результаты; отсутствие evidence; удаление неуспешных серий; публикация секретов; утверждение exactly-once или автоматического переноса старых очередей.

**Не входит в ДЗ:** реализация transactional outbox, RabbitMQ-кластер из нескольких узлов, backup/restore, Elasticsearch, production-алерты и очистка всех исторических очередей.

## Как сдать

1. `git add . && git commit -m "ДЗ 10: RabbitMQ для Boardy"` → `git push -u origin lab10`.
2. Откройте **Pull request** `lab10` → `main`, в описании `Closes #<номер задачи>`.
3. Сдано в срок, если PR открыт до срока — время фиксирует GitHub.
