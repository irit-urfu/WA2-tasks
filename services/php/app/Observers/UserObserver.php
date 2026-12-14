<?php

namespace App\Observers;

use App\Models\User;
use App\Support\RabbitMQ;

class UserObserver
{
    public function saved(User $user): void
    {
        if (! $user->wasChanged('name')) {
            return;
        }

        RabbitMQ::publish('user.renamed', [
            'id' => $user->id,
            'new_name' => $user->name,
        ]);
    }
}
