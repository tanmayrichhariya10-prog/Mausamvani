# Mausamvani
**Your Intelligent Weather Companion**

This is the first clean-code foundation for the continuing Mausamvani project. It uses free services by default and does not require a weather API key.

## Features in this foundation
- Responsive weather dashboard
- City lookup and current conditions
- Five-day forecast
- Map-click weather lookup with Leaflet and OpenStreetMap
- Celsius/Fahrenheit display toggle
- Starter bilingual (English/Hindi) weather assistant grounded in fetched data
- SQLite search history
- Clear API error handling
- Basic automated tests

## Free data services and attribution
- Weather and forecast data: [Open-Meteo](https://open-meteo.com/). Review its current terms and attribution requirements before public deployment.
- Map tiles: [OpenStreetMap](https://www.openstreetmap.org/) contributors. The public tile service has a usage policy; do not treat it as unlimited production hosting.
- Map library: [Leaflet](https://leafletjs.com/).
- Fonts and browser libraries are loaded from external CDNs in this starter.

## Requirements
- Python 3.10+
- Internet connection
- Modern browser

## Windows setup (PowerShell)
Open PowerShell in this folder:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
python app.py
```

Open `http://127.0.0.1:5000`.

If PowerShell blocks activation, run the app using the virtual environment interpreter directly:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

## Run tests
```powershell
python -m unittest discover -s tests -v
```

## Important scope notes
- The assistant in this foundation is deterministic/rule-based. It does not call Gemini or another paid LLM, so it has no AI quota dependency. A separately configurable LLM can be added after the weather engine and fallback are tested.
- Historical climate charts, official severe-weather alerts, live weather radar overlays, and deployment are not claimed as implemented yet. Each needs a suitable data source and must be validated before being presented as live.
- Weather provider availability, forecast coverage, and usage terms may change.
- Never commit `.env` or API keys to GitHub.

## Project layout
```text
Mausamvani/
├── app.py
├── config.py
├── services/
├── database/
├── templates/
├── static/
└── tests/
```
