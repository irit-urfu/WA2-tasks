# ДЗ 9. Kubernetes для Boardy

> **Срок:** 09.12.2026, 14:00 (Екатеринбург) · **Сдача:** Pull request `lab9` → `main`, в описании `Closes #<номер задачи>`

## Цель

Перенести Boardy из ДЗ 8 в учебный кластер k3d/Kubernetes, запустить его декларативно и проверить:

- работу всех функций;
- обновление образов без простоя;
- масштабирование под нагрузкой;
- поведение при отказах и перезапуске.

Основной принцип: **запущенный Pod ещё не доказывает выполнение НФТ. Нужны измерения и протокол.**

**Этот вариант деплоя был полностью проверен** по ПМИ в заявленной среде: чистый и повторный запуск, выкатка и откат, HPA, отказы, WebSocket reconnect и перезапуск. Пределы проверки перечислены в методичке и протоколе.

## Перед началом

- Boardy из ДЗ 8 работает: Passport/PKCE, обе БД, CRUD комментариев, WebSocket, Pub/Sub и кэш.
- Менять авторизацию, переносить комментарии или переписывать бизнес-логику не нужно.
- `git checkout main && git pull` → `git checkout -b lab9`.
- Методичка: `lab/lab9/Методичка — Kubernetes для ДЗ 8, практика 9 (Шадрин Д.Б., проверенная).docx`.
- Файлы для работы: `lab/lab9/Boardy — Kubernetes из ДЗ 8.zip`.
- Проверенные версии: k3d `5.9.0`, k3s и kubectl `1.35.5`, Node.js 24.
- Работа выполняется из корня репозитория.
- Нагрузку и учения выполняйте на учебных данных. Не повторяйте POST после неизвестного результата: операция могла уже выполниться.

## 1. Зафиксировать исходное состояние

Запишите:

- версию проекта;
- адреса ленты, health, комментариев и WebSocket;
- расположение сессий, БД, кэша и JWT-ключей;
- результат исходного E2E или CRUD-сценария.

Если исходный Boardy не работает, укажите ошибку в отчёте и остановитесь на ней, а не маскируйте её Kubernetes-настройками.

## 2. Создать кластер и собрать образы

```bash
bash lab/lab9/create-cluster.sh
kubectl config use-context k3d-boardy-lab9
kubectl config current-context
kubectl version
kubectl get nodes -o wide
kubectl get svc -A
```

Ожидаются два узла `Ready`, контекст `k3d-boardy-lab9` и отсутствие Service `traefik` в `kube-system`.

Соберите и импортируйте образы:

```bash
bash lab/lab9/build.sh
```

Сценарий должен создать и импортировать:

- `boardy-php:v1` и `boardy-php:v2`;
- `boardy-api:v1` и `boardy-api:v2`;
- `boardy-nginx:v1` и `boardy-nginx:v2`;
- `mysql:8.0`;
- `redis:7-alpine`;
- `rancher/mirrored-metrics-server:v0.8.1`;
- `rancher/mirrored-coredns-coredns:1.14.3`;
- `rancher/local-path-provisioner:v0.0.36`;
- `rancher/klipper-lb:v0.4.17`.

После импорта сценарий пересоздаёт системные Pod CoreDNS, Metrics Server и local-path-provisioner: это отменяет попытки pull, которые могли начаться до импорта и зависнуть.

Код и зависимости должны находиться внутри образов. Не используйте `latest` и bind mount исходников с ноутбука.

## 3. Настроить конфигурацию и данные

```bash
kubectl apply -f lab/lab9/k8s/00-config.yaml
```

Создайте Secret из существующих ключей ДЗ 8:

```bash
kubectl -n boardy create secret generic boardy-comment-jwt \
  --from-file=comments-private.pem=infra/keys/comments-private.pem \
  --from-file=comments-public.pem=infra/keys/comments-public.pem \
  --dry-run=client -o yaml | kubectl apply -f -
```

Содержимое ключей не выводите в терминал и не коммитьте. Не генерируйте новые ключи поверх уже используемых.

Запустите MySQL и Redis:

```bash
kubectl apply -f lab/lab9/k8s/10-data.yaml
kubectl -n boardy rollout status deployment/mysql --timeout=300s
kubectl -n boardy rollout status deployment/redis --timeout=300s
kubectl -n boardy get pvc
```

Ожидаются MySQL и Redis `1/1`, PVC `mysql-data` в состоянии `Bound`.

## 4. Выполнить начальную миграцию

```bash
kubectl apply -f lab/lab9/k8s/20-migrate.yaml
kubectl -n boardy wait --for=condition=complete \
  job/boardy-migrate-v1 --timeout=180s
kubectl -n boardy logs job/boardy-migrate-v1
```

Job должна завершиться `Complete 1/1`, выполнить миграции и seed.

Она не должна запускать Composer или самописные генераторы. При ошибке сохраните журнал, а не запускайте приложения поверх неё.

## 5. Запустить приложения

```bash
kubectl apply -f lab/lab9/k8s/30-apps.yaml
kubectl -n boardy rollout status deployment/php --timeout=180s
kubectl -n boardy rollout status deployment/api --timeout=180s
kubectl -n boardy rollout status deployment/nginx --timeout=180s
kubectl -n boardy get pods,endpointslice
curl -i http://localhost:18090/health
curl -fsS http://localhost:18090/release.txt
```

Ожидаются:

- PHP `2/2`;
- FastAPI `2/2`;
- nginx `2/2`;
- health `200`;
- версия `v1`.

## 6. Проверить функциональность

```bash
node lab/lab9/e2e.mjs lab/lab9/evidence/e2e-initial.json
```

Проверьте:

- регистрацию и получение JWT;
- ошибки 401, 403 и 422;
- create, update и delete комментария;
- права владельца;
- свежесть кэша;
- получение трёх событий двумя WebSocket-клиентами;
- публикацию объявления и инвалидацию кэша ленты.

Ожидаемый эталон — **15/15 проверок**. При ошибке сохраните JSON и не переходите к нагрузке.

## 7. Проверить выкатку и откат образов

Выполните:

```bash
bash lab/lab9/rollout.sh v2 75
curl -fsS http://localhost:18090/release.txt
bash lab/lab9/rollout.sh v1 75
curl -fsS http://localhost:18090/release.txt
node lab/lab9/e2e.mjs lab/lab9/evidence/e2e-after-rollback.json
```

Во время каждого перехода непрерывно измеряйте:

- ленту;
- health API;
- список комментариев;
- метку версии;
- `/comments/token` с сессией зарегистрированного пользователя;
- WebSocket: подключения, разрывы, ошибки и reconnect.

Сохраните все статусы, `errorsByPath`, p50, p95, max и WebSocket-состояние.

Версии v1/v2 собраны из одного кода ДЗ 8 и отличаются только `release.txt`. Поэтому этот сценарий проверяет **замену образов, а не миграцию БД**. Не заявляйте обратное.

## 8. Проверить масштабирование

Проверьте ресурсы и метрики:

```bash
kubectl -n boardy top pods
kubectl top nodes
kubectl apply -f lab/lab9/k8s/40-hpa.yaml
kubectl -n boardy get hpa
```

Для PHP и FastAPI должны быть заданы:

- минимум 2 копии;
- максимум 4 копии;
- цель CPU 50 % относительно requests.

Запустите 100 одновременных клиентов:

```bash
bash lab/lab9/hpa-test.sh 120
```

Сохраните:

- начальное и итоговое число копий;
- время масштабирования;
- запросы и ошибки по каждому пути;
- p50, p95 и max;
- CPU и память Pod и узлов.

После учения HPA должен быть удалён, а PHP и FastAPI возвращены к двум копиям:

```bash
node lab/lab9/e2e.mjs lab/lab9/evidence/e2e-after-hpa.json
```

## 9. Провести учения с отказами и перезапуском

Выполняйте команды по отдельности. При ошибках Redis/MySQL сценарий намеренно вернёт ненулевой код и сохранит результат.

```bash
bash lab/lab9/drill-pod.sh php graceful 45
bash lab/lab9/drill-pod.sh api forced 45
bash lab/lab9/drill-pod.sh redis forced 45
bash lab/lab9/drill-pod.sh mysql forced 45
```

Для каждого учения запишите:

- выбранный Pod и способ удаления;
- ошибки по путям;
- таймауты и задержки;
- восстановление нужного числа копий;
- состояние сессии и WebSocket.

**Redis и MySQL не нужно делать отказоустойчивыми в этом ДЗ.** Если их отказ вызвал ошибки, это корректный отрицательный результат — зафиксируйте его.

Затем проверьте перезапуск:

```bash
bash lab/lab9/restart-persistence.sh
node lab/lab9/e2e.mjs lab/lab9/evidence/e2e-final.json
```

Проверьте:

- совпадение количества пользователей, объявлений и комментариев;
- время восстановления HTTP;
- время готовности всех Deployment;
- финальный E2E.

PVC не считается резервной копией. Не заявляйте backup/restore, если его не было.

## 10. Оформить отчёт

В `lab/lab9/report.md` заполните:

**требование → решение → проверка → фактический результат → статус → ограничение.**

Обязательные строки:

- `4.6.4.3.2` — выкатка;
- `4.6.4.2.2` — 100 одновременных пользователей;
- `ФТ-1.1-Н1` — время ленты;
- `4.6.4.2.3` — CPU и память;
- `4.6.4.3.3` — отказ компонента;
- `4.6.4.7.2` — автономный запуск;
- `4.6.1.5` — переезд к другому провайдеру;
- `4.6.4.3.1` — готовность за месяц;
- `4.6.4.9.1` — гибель сервера и восстановление.

Отдельно добавьте один ADR: почему выбран Kubernetes, какую более простую альтернативу отвергли и какую цену принимает команда.

## Что сдать

| Что | Где |
|---|---|
| Dockerfiles и nginx-конфигурация | `services/php/`, `infra/nginx/` |
| Манифесты | `lab/lab9/k8s/` |
| Команды запуска и учений | `lab/lab9/*.sh`, `lab/lab9/*.mjs` |
| Исходный и финальный E2E | `lab/lab9/evidence/` |
| Выкатка, откат, HPA и отказы | `lab/lab9/evidence/` |
| Перезапуск и сверка данных | `lab/lab9/evidence/cluster-restart.txt` |
| Таблица НФТ и ограничения | `lab/lab9/report.md` |
| Обоснование решения | `docs/adr/ADR-009-kubernetes.md` |

## Критерии приёмки

| # | Критерий | Баллы |
|---|---|---|
| 1 | Кластер, образы, конфигурация и автономный запуск | 20 |
| 2 | MySQL, Redis, PVC, миграционная Job и приложения | 20 |
| 3 | Полный функциональный E2E | 15 |
| 4 | Выкатка и откат с сырыми результатами | 20 |
| 5 | HPA и нагрузка от 100 клиентов с измерениями | 15 |
| 6 | Учения с отказами, перезапуск, отчёт и ADR | 10 |
| | **Итого** | **100** |

**Не принимается:** только `kubectl get pods`; переписывание работающей архитектуры; скрытые ошибки; выдуманные замеры; автоматический повтор POST; публикация реальных секретов; утверждение, что Kubernetes устраняет отказ общей БД; отсутствие сырых результатов.

**Не входит в ДЗ:** кластер MySQL/Redis, backup/restore, миграция схемы БД, Ingress, service mesh, облачный многоузловой кластер и доказательство месячной готовности.

## Как сдать

1. `git add . && git commit -m "ДЗ 9: Kubernetes для Boardy"` → `git push -u origin lab9`.
2. Откройте **Pull request** `lab9` → `main`, в описании `Closes #<номер задачи>`.
3. Сдано в срок, если PR открыт до срока — время фиксирует GitHub.
