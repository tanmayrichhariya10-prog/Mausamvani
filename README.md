# Mausamvani
### A Conversational Weather Assistant for Forecasting, Alerts and Weather Information

Mausamvani is a web-based weather assistant that brings location-based weather information, interactive map exploration, supported conversational queries, historical analytics and experimental machine-learning estimates into one interface.

**Live application:** https://mausamvani-production-97304652.up.railway.app/  
**GitHub repository:** https://github.com/tanmayrichhariya10-prog/Mausamvani

## Highlights
- Current weather and seven-day forecast using Open-Meteo.
- Interactive Leaflet map with location selection and weather layers.
- Weather-focused chat interface for supported questions.
- Multi-city dashboard covering Bhopal, Indore, Jabalpur, Delhi, Mumbai, Hyderabad, Bengaluru, Pune, Chennai and Kolkata.
- Historical observation collection and analytics dashboards.
- Informational threshold alerts and browser notifications.
- AI weather report PDF generation.
- Experimental ML and time-series prediction workflows.
- Hindi/English support and voice input/output where supported.
- SQLite persistence and automated database backup workflow.

## Technology
- **Backend:** Python, Flask, Gunicorn
- **Frontend:** HTML, CSS, JavaScript
- **Weather data:** Open-Meteo
- **Maps:** Leaflet, OpenStreetMap
- **Database:** SQLite
- **Data/ML:** Pandas, NumPy, scikit-learn
- **Deployment:** Railway

## Architecture
1. Browser frontend collects location and user input.
2. Flask routes validate requests and coordinate application services.
3. Weather service retrieves provider data; other service modules handle chat, analytics, alerts, reports and ML workflows.
4. SQLite stores selected application records such as weather observations and search/alert history.
5. The frontend renders weather cards, charts, map layers and assistant responses.

## Run locally (Windows PowerShell)
```powershell
git clone https://github.com/tanmayrichhariya10-prog/Mausamvani.git
cd Mausamvani
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
python app.py
```
Open the local address printed by Flask. If the project README or deployment configuration specifies a different supported Python version or startup command, follow the repository configuration.

## Configuration
Use environment variables for deployment-specific settings. Common settings include:
- `MAUSAMVANI_DB`: database path (Railway volume path in production: `/data/mausamvani.db`).
- `REQUEST_TIMEOUT`: external request timeout.
- `ADMIN_PASSWORD`: server-side password protecting administrative operations.

Never commit real `.env` files, passwords, database files, or backups. Keep `.env.example` limited to placeholders.

## Railway deployment
The production deployment uses Gunicorn and a persistent volume mounted at `/data`. The configured start command is:
```bash
gunicorn wsgi:app --workers 1 --threads 4 --timeout 120
```
Health endpoint: `/api/health`. Set `MAUSAMVANI_DB=/data/mausamvani.db` and configure `ADMIN_PASSWORD` in Railway Variables. Do not put secrets in source code.

## Data and model limitations
- Weather values and forecasts depend on Open-Meteo availability, coverage and provider updates.
- Stored observations are records collected by this application; they are not certified climate archives.
- The chat assistant is a domain-focused implementation for supported weather questions, not a general-purpose large language model.
- ML outputs are experimental estimates based on the available stored observations. Scores can change with data volume, split strategy, city and observation quality; they are not official meteorological forecasts.
- Application-generated threshold alerts are informational and are not official government warnings.
- Provider outages and network issues may cause gaps in collected observations.

## Security and reliability
- Administrative operations are protected by a server-side password.
- API error handling avoids exposing internal exception details to clients.
- Keep credentials and database backups outside the public repository.
- The project includes a local backup workflow and a non-destructive restoration test procedure. Always restore to a copy first and preserve the production database.

## Verification
Before a release, check:
- `/api/health` returns a healthy response.
- Homepage and all dashboard sections load.
- Location search and current weather work.
- Forecast and map layers work.
- Chat, alerts and notifications work.
- Analytics and report generation work.
- Collector status and database persistence are healthy.
- No secrets, `.db` files or backup archives are committed.

## Academic project
**Student:** Tanmay Richhariya  
**Programme:** B.Tech, AI & Data Science  
**Institute:** Lakshmi Narain College of Technology – Excellence  
**University:** RGPV  
**Academic session:** 2024–2028  
**Project guide:** Gaurav Saxena

## License
Add a license only after choosing the license terms you intend to apply.
