<?php

namespace App\Support;

use Illuminate\Support\Facades\Log;
use PhpAmqpLib\Channel\AMQPChannel;
use PhpAmqpLib\Connection\AMQPStreamConnection;
use PhpAmqpLib\Message\AMQPMessage;
use Ramsey\Uuid\Uuid;

final class RabbitMQ
{
    private static function open(): array
    {
        $connection = new AMQPStreamConnection(
            env('RABBITMQ_HOST', 'rabbitmq'),
            (int) env('RABBITMQ_PORT', 5672),
            env('RABBITMQ_USER', 'boardy'),
            env('RABBITMQ_PASSWORD', 'boardy')
        );
        $channel = $connection->channel();
        $channel->exchange_declare('boardy.events', 'topic', false, true, false);
        $channel->confirm_select();
        $channel->set_nack_handler(function (AMQPMessage $message): void {
            throw new \RuntimeException('RabbitMQ отклонил сообщение ' . $message->get('message_id'));
        });
        return [$connection, $channel];
    }

    public static function publish(string $eventType, array $payload): string
    {
        $eventId = $payload['event_id'] ?? Uuid::uuid4()->toString();
        $event = ['event_id' => $eventId, 'type' => $eventType, 'data' => $payload];
        [$connection, $channel] = self::open();
        try {
            $message = new AMQPMessage(json_encode($event, JSON_THROW_ON_ERROR), [
                'content_type' => 'application/json',
                'delivery_mode' => AMQPMessage::DELIVERY_MODE_PERSISTENT,
                'message_id' => $eventId,
                'type' => $eventType,
            ]);
            $channel->basic_publish($message, 'boardy.events', $eventType);
            $channel->wait_for_pending_acks(5.0);
            Log::info('rabbit.published', ['event_id' => $eventId, 'type' => $eventType]);
            return $eventId;
        } finally {
            $channel->close();
            $connection->close();
        }
    }
}
