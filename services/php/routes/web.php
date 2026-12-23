<?php

use App\Http\Controllers\AdController;
use App\Http\Controllers\AuthController;
use App\Http\Controllers\CommentTokenController;
use App\Http\Controllers\UserController;
use Illuminate\Support\Facades\Route;

Route::get('/', [AdController::class, 'index']);
Route::get('/ads/create', [AdController::class, 'create'])->middleware('auth');
Route::post('/ads', [AdController::class, 'store'])->middleware(['auth', 'rate.limit:ads,10,3600,3600']);
Route::get('/ads/{id}', [AdController::class, 'show']);
Route::get('/comments/token', CommentTokenController::class)->middleware('auth');

Route::get('/login', [AuthController::class, 'showLogin'])->name('login');
Route::post('/login', [AuthController::class, 'login'])->middleware('rate.limit:login,5,60,900');
Route::get('/register', [AuthController::class, 'showRegister']);
Route::post('/register', [AuthController::class, 'register'])->middleware('rate.limit:register,3,3600,3600');
Route::post('/logout', [AuthController::class, 'logout']);

Route::get('/auth/github', [AuthController::class, 'githubRedirect']);
Route::get('/auth/github/callback', [AuthController::class, 'githubCallback']);

Route::get('/users', [UserController::class, 'index']);
