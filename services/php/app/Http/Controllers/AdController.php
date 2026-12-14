<?php

namespace App\Http\Controllers;

use App\Models\Ad;
use App\Models\Category;
use App\Models\User;
use App\Support\Metrics;
use App\Support\RabbitMQ;
use Illuminate\Http\Request;
use Illuminate\Support\Facades\Log;
use Illuminate\Support\Facades\Cache;
use Illuminate\Support\Facades\Mail;

class AdController extends Controller
{
    public function index(Request $request)
    {
        $feedKey = 'feed:q:'.md5((string) $request->query('q', ''))
            .':page:'.max(1, (int) $request->query('page', 1));
        $cacheEnabled = filter_var(env('FEED_CACHE_ENABLED', true), FILTER_VALIDATE_BOOL);
        $cacheHit = $cacheEnabled && Cache::tags(['feed'])->has($feedKey);

        $load = function () use ($request) {
            $ads = Ad::with(['user', 'category'])
                ->when($request->q, function ($query) use ($request) {
                    $query->where('title', 'like', "%{$request->q}%")
                        ->orWhere('description', 'like', "%{$request->q}%");
                })
                ->latest()
                ->paginate(10)
                ->withQueryString();

            return view('feed-list', ['ads' => $ads])->render();
        };

        $feedContent = $cacheEnabled
            ? Cache::tags(['feed'])->remember($feedKey, 30, $load)
            : $load();
        $categories = \App\Models\Category::orderBy('name')->get();

        return response()->view('feed', compact('feedContent', 'categories'))
            ->header('X-Feed-Cache', $cacheHit ? 'hit' : 'miss');
    }

    public function create()
    {
        return view('ads.create', ['categories' => Category::all()]);
    }

    public function store(Request $request)
    {
        $data = $request->validate([
            'title' => 'required|string|max:255',
            'description' => 'required|string',
            'price' => 'required|numeric',
            'category_id' => 'nullable|exists:categories,id',
        ]);

        $ad = Ad::create([
            'user_id' => auth()->id(),
            'category_id' => $data['category_id'] ?? null,
            'title' => $data['title'],
            'description' => $data['description'],
            'price' => $data['price'],
            'status' => 'active',
        ]);

        Log::channel('audit')->info('ad_created', ['user_id' => auth()->id(), 'ad_id' => $ad->id]);
        Cache::tags(['feed'])->flush();

        try {
            $users = User::all();
            Mail::raw("Новое объявление: {$ad->title}", function ($message) use ($users) {
                $message->to($users->pluck('email')->toArray())
                        ->subject('Новое объявление на Boardy');
            });
        } catch (\Throwable $e) {
            Log::error('Failed to send notification emails: ' . $e->getMessage());
        }

        Metrics::$adsCreated++;

        try {
            RabbitMQ::publish('new_ad_channel', [
                'id' => $ad->id,
                'title' => $ad->title,
                'price' => $ad->price,
            ]);
        } catch (\Throwable $e) {
            Log::error('Failed to publish new_ad to RabbitMQ: ' . $e->getMessage());
            throw $e;
        }


        return redirect('/ads/'.$ad->id)->with('status', 'Объявление опубликовано');
    }

    public function show($id)
    {
        $ad = Ad::with(['category', 'user', 'comments.user'])->findOrFail($id);

        return view('ads.show', compact('ad'));
    }
}
