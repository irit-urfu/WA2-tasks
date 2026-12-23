<?php

namespace App\Http\Middleware;

use Closure;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Cache;
use Symfony\Component\HttpFoundation\Response;

class RateLimit
{
    public function handle(Request $request, Closure $next, string $scope, int $maxAttempts, int $windowSeconds, int $blockSeconds): Response
    {
        $base = "rate_limit:{$scope}:{$request->ip()}";
        $blockedKey = "{$base}:blocked";
        $attemptsKey = "{$base}:attempts";

        if (Cache::has($blockedKey)) {
            return response()->json(['message' => 'Слишком много попыток'], 429)
                ->header('Retry-After', (string) $blockSeconds);
        }

        $attempts = Cache::increment($attemptsKey);
        if ($attempts === 1) {
            Cache::put($attemptsKey, $attempts, $windowSeconds);
        }

        if ($attempts > $maxAttempts) {
            Cache::put($blockedKey, true, $blockSeconds);
            return response()->json(['message' => 'Слишком много попыток'], 429)
                ->header('Retry-After', (string) $blockSeconds);
        }

        return $next($request);
    }
}
