<?php

require dirname(__DIR__) . '/vendor/autoload.php';
$app = require dirname(__DIR__) . '/bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();

if ($argc !== 4) {
    fwrite(STDERR, "Использование: php bin/publish-rabbit-event.php TYPE EVENT_ID '{\"key\":\"value\"}'\n");
    exit(64);
}

[, $eventType, $eventId, $json] = $argv;
if ($eventId === '') {
    fwrite(STDERR, "EVENT_ID не должен быть пустым\n");
    exit(64);
}

try {
    $data = json_decode($json, true, 512, JSON_THROW_ON_ERROR);
} catch (JsonException $exception) {
    fwrite(STDERR, "DATA должна быть JSON-объектом: {$exception->getMessage()}\n");
    exit(64);
}

if (!is_array($data)) {
    fwrite(STDERR, "DATA должна быть JSON-объектом\n");
    exit(64);
}

$data['event_id'] = $eventId;
echo App\Support\RabbitMQ::publish($eventType, $data), PHP_EOL;
