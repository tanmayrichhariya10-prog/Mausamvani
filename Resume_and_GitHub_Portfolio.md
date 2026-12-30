# Resume and GitHub Portfolio Content — Mausamvani

## Resume project entry
**Mausamvani | Conversational Weather Assistant**  
*Python, Flask, JavaScript, SQLite, Open-Meteo, Leaflet, Pandas, NumPy, scikit-learn, Railway*

- Developed and deployed a full-stack weather assistant integrating Open-Meteo data, location search, seven-day forecasts and an interactive Leaflet map.
- Built a weather-focused chat interface, bilingual support, voice interaction, informational alerts and a ten-city dashboard.
- Implemented SQLite-based weather observation storage, historical analytics, charting and PDF weather reports.
- Added experimental regression and time-series prediction workflows; documented dataset limitations and evaluated model performance using chronological data splits.
- Deployed the Flask application on Railway with Gunicorn, a persistent database volume, health checks and an automated backup/recovery workflow.
- Improved application security by moving administrative credentials to environment configuration and addressing CodeQL findings; latest reported scan showed zero open alerts.

**Live:** https://mausamvani-production-97304652.up.railway.app/  
**Source:** https://github.com/tanmayrichhariya10-prog/Mausamvani

## Short version (for a one-page resume)
Built and deployed Mausamvani, a Flask-based conversational weather assistant featuring Open-Meteo integration, interactive maps, multi-city weather dashboards, alerts, historical analytics, PDF reports and experimental ML predictions. Implemented SQLite persistence, Railway deployment, health checks and database backup/recovery.

## LinkedIn project description
Mausamvani is a full-stack conversational weather assistant built with Python, Flask, JavaScript and SQLite. It integrates Open-Meteo weather data, interactive Leaflet maps, multi-city dashboards, a weather-focused chat interface, informational alerts, historical analytics, PDF reports and experimental machine-learning estimates. Deployed on Railway with persistent storage, health checks and a database backup workflow.

## GitHub portfolio checklist
- [ ] Confirm README live links and setup commands.
- [ ] Add 4–6 clean screenshots: home/current weather, forecast, map, chat, analytics, multi-city dashboard.
- [ ] Add a short demo video or link to the recorded demo.
- [ ] Ensure `.env`, database files, backups and credentials are ignored and absent from tracked history.
- [ ] Keep `.env.example` limited to placeholders.
- [ ] Add a `docs/` folder for the project report and architecture notes if appropriate.
- [ ] Add a license only if you have selected one.
- [ ] Pin Mausamvani on your GitHub profile.
- [ ] Add the live demo and repository links to LinkedIn and your resume.
- [ ] Recheck CodeQL and Dependabot after future dependency or code changes.

## Interview talking points
1. **Why this project?** To make location-based weather information easier to access through one dashboard and a supported conversational interface.
2. **Architecture?** JavaScript frontend → Flask routes → service modules → Open-Meteo / SQLite → JSON responses and rendered UI.
3. **Database?** SQLite stores selected observations and application history. The actual schema is documented in the revised report; do not describe conceptual tables as implemented tables.
4. **Reliability?** Input validation, controlled API errors, health endpoint, persistent Railway volume and local backups.
5. **ML?** Explain the target, chronological split, baseline comparison and limitations. Avoid claiming the model is a certified forecast or generalizing a score across all cities.
6. **Challenges?** External API failures/rate limits, persistent database configuration, data collection continuity, deployment debugging and secret handling.
7. **What would you improve?** More robust data-quality monitoring, richer test automation, calibrated prediction intervals and expanded documentation.

## Details still needed for a complete personal resume
Do not invent these: phone number, professional email, LinkedIn profile URL, LeetCode URL, exact CGPA/SGPA to display, other projects, internships, certifications and verified skills.
