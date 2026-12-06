# Videoflix API

Backend for Videoflix, a video streaming platform. Built with Django REST Framework, PostgreSQL, Redis/RQ and FFmpeg (HLS). Authentication uses JWT in HttpOnly cookies.

## Requirements

- Docker Desktop
- Git

## Setup

```bash
git clone https://github.com/miloo-p/videoflix-api.git
cd videoflix-api
cp .env.template .env
```

Edit `.env` and set at least `SECRET_KEY`, the `DB_*` values and the `DJANGO_SUPERUSER_*` values.

```bash
docker compose up --build
```

The API runs at `http://127.0.0.1:8000/api/`.

## Usage

- Admin: `http://127.0.0.1:8000/admin/` (log in with the superuser email and password from `.env`)
- Upload a video in the admin. A background worker converts it to 480p, 720p and 1080p (HLS) and creates a thumbnail.
- Frontend: serve it with Live Server on `http://127.0.0.1:5500`.

## Emails

- `EMAIL_HOST` left at the template value: emails are printed to the log (`docker compose logs web`).
- Real `EMAIL_*` values: emails are sent via SMTP.

Optional `.env` variables for the links in emails:

| Variable | Default |
|---|---|
| `FRONTEND_URL` | `http://127.0.0.1:5500` |
| `BACKEND_URL` | `http://127.0.0.1:8000` |

## Endpoints

| Method | URL | Description |
|---|---|---|
| POST | `/api/register/` | Register a user, sends activation email |
| GET | `/api/activate/<uidb64>/<token>/` | Activate account |
| POST | `/api/login/` | Log in, sets JWT cookies |
| POST | `/api/logout/` | Log out, blacklists refresh token |
| POST | `/api/token/refresh/` | New access token |
| POST | `/api/password_reset/` | Send password reset email |
| POST | `/api/password_confirm/<uidb64>/<token>/` | Set new password |
| GET | `/api/video/` | List all videos (auth required) |
| GET | `/api/video/<movie_id>/<resolution>/index.m3u8` | HLS playlist (auth required) |
| GET | `/api/video/<movie_id>/<resolution>/<segment>/` | HLS segment (auth required) |

## Tests

```bash
docker compose exec web python manage.py test
```
