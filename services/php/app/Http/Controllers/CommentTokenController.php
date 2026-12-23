<?php

namespace App\Http\Controllers;

use App\Support\CommentJwt;
use Illuminate\Http\Request;

class CommentTokenController extends Controller
{
    public function __invoke(Request $request)
    {
        return response()->json([
            'access_token' => CommentJwt::encode([
                'sub' => (string) $request->user()->id,
                'name' => $request->user()->name,
            ]),
            'token_type' => 'Bearer',
            'expires_in' => 900,
        ]);
    }
}
