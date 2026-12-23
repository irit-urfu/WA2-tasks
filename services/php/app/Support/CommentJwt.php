<?php

namespace App\Support;

use Firebase\JWT\JWT;

final class CommentJwt
{
    public static function encode(array $claims): string
    {
        $now = time();

        return JWT::encode(array_merge($claims, [
            'iss' => 'boardy-laravel',
            'aud' => 'boardy-comments',
            'iat' => $now,
            'exp' => $now + 900,
        ]), file_get_contents(getenv('COMMENT_JWT_PRIVATE_KEY')), 'RS256');
    }
}
