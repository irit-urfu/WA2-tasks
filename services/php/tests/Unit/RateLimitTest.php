<?php

namespace Tests\Unit;

use App\Http\Middleware\RateLimit;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Cache;
use Tests\TestCase;

class RateLimitTest extends TestCase
{
    protected function setUp(): void
    {
        parent::setUp();
        Cache::flush();
    }

    public function test_five_attempts_are_allowed_and_sixth_is_rejected(): void
    {
        $middleware = new RateLimit();
        $next = fn () => response('ok', 200);

        for ($i = 0; $i < 5; $i++) {
            $request = Request::create('/login', 'POST', [], [], [], [], ['REMOTE_ADDR' => '203.0.113.10']);
            $this->assertSame(200, $middleware->handle($request, $next, 'login', 5, 60, 900)->getStatusCode());
        }

        $request = Request::create('/login', 'POST', [], [], [], [], ['REMOTE_ADDR' => '203.0.113.10']);
        $response = $middleware->handle($request, $next, 'login', 5, 60, 900);
        $this->assertSame(429, $response->getStatusCode());
        $this->assertSame('900', $response->headers->get('Retry-After'));
    }

    public function test_other_scope_has_independent_counter(): void
    {
        $middleware = new RateLimit();
        $next = fn () => response('ok', 200);

        for ($i = 0; $i < 6; $i++) {
            $request = Request::create('/login', 'POST', [], [], [], [], ['REMOTE_ADDR' => '203.0.113.10']);
            try {
                $middleware->handle($request, $next, 'login', 5, 60, 900);
            } catch (\Throwable) {
            }
        }

        $request = Request::create('/login', 'POST', [], [], [], [], ['REMOTE_ADDR' => '203.0.113.10']);
        $this->assertSame(200, $middleware->handle($request, $next, 'comments', 5, 60, 60)->getStatusCode());
    }
}
