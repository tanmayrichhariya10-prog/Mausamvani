# Mausamvani — build status

## Completed in this starter
- [x] Clean Flask application structure
- [x] Open-Meteo city geocoding and current/forecast retrieval
- [x] Weather API routes with validation and readable errors
- [x] Responsive dashboard UI
- [x] Five-day forecast cards
- [x] Leaflet map with coordinate lookup
- [x] Celsius/Fahrenheit display
- [x] Starter bilingual weather assistant with deterministic fallback
- [x] SQLite search history
- [x] Unit tests for assistant logic

## Not yet implemented / must be verified
- [ ] Live API smoke test on the user's computer
- [ ] Historical climate data and charts (requires a distinct historical data source)
- [ ] Official warning/advisory integration (source and regional coverage to be selected)
- [ ] Real LLM integration (optional; fallback must remain functional)
- [ ] Weather overlays (requires compatible weather tile/data provider)
- [ ] Full Hindi UI translation and expanded Hindi query understanding
- [ ] Accessibility audit and browser/device testing
- [ ] Deployment and production hardening

## Known constraints
- The initial version uses Open-Meteo and therefore does not need an OpenWeatherMap key.
- The chatbot is a rule-based starter, not an LLM.
- External CDNs and public map tiles need internet access and have their own availability/usage policies.
- The application has not yet been tested against live services in the user's local environment.

- [x] Phase 4, Step 4: map alert screening for high temperature, elevated precipitation and strong wind using sampled current Open-Meteo data
- [ ] Official warning/advisory integration remains separate; map alerts use configurable app thresholds and are not government-issued warnings

- [x] Phase 4, Step 5: interactive 24-hour forecast timeline with selectable hourly cards, slider, temperature, condition, rain probability and precipitation details

- [x] Phase 4, Step 6: seven-day forecast cards using Open-Meteo daily forecast data
- [x] Phase 4, Step 7: selected-location air-quality panel with US AQI category, PM2.5, PM10, CO, NO2, O3 and SO2; modelled data disclaimer

- [x] Phase 4, Step 8: dynamic weather-based suggestions for clothing, umbrella use, outdoor activity, hydration and travel using current conditions and forecast precipitation.
