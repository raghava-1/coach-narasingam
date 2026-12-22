# Coach Narasingam

AI gym trainer, mentor and dietitian on Telegram. Feels like texting a real coach.

## Architecture

- **Backend**: FastAPI + python-telegram-bot (webhook mode)
- **Mini App**: React + Vite + Tailwind (Telegram WebApp)
- **Database**: Supabase (Postgres) -- Mumbai region
- **LLM**: Claude API via swappable `CoachLLM` interface

## Setup

### Backend
```bash
cd backend
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # fill in your keys
uvicorn app.main:app --reload
```

### Mini App
```bash
cd mini-app
npm install
npm run dev
```

## Environment Variables

See `backend/.env.example` for required keys.
