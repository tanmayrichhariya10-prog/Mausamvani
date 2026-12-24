"""Background collection of current weather observations for fixed Indian cities."""
from datetime import datetime, timezone
from threading import Event, Lock, Thread


COLLECTION_INTERVAL_SECONDS = 30 * 60

# Fixed coordinates avoid repeated geocoding and ensure the intended city is used.
SUPPORTED_CITIES = [
    {"name": "Bhopal", "latitude": 23.2599, "longitude": 77.4126},
    {"name": "Indore", "latitude": 22.7196, "longitude": 75.8577},
    {"name": "Jabalpur", "latitude": 23.1815, "longitude": 79.9864},
    {"name": "Delhi", "latitude": 28.6139, "longitude": 77.2090},
    {"name": "Mumbai", "latitude": 19.0760, "longitude": 72.8777},
    {"name": "Hyderabad", "latitude": 17.3850, "longitude": 78.4867},
    {"name": "Bengaluru", "latitude": 12.9716, "longitude": 77.5946},
    {"name": "Pune", "latitude": 18.5204, "longitude": 73.8567},
    {"name": "Chennai", "latitude": 13.0827, "longitude": 80.2707},
    {"name": "Kolkata", "latitude": 22.5726, "longitude": 88.3639},
]


class MultiCityWeatherCollector:
    def __init__(self, weather_service, save_snapshot, interval_seconds=COLLECTION_INTERVAL_SECONDS):
        self.weather_service = weather_service
        self.save_snapshot = save_snapshot
        self.interval_seconds = max(60, int(interval_seconds))
        self._stop_event = Event()
        self._lock = Lock()
        self._thread = None
        self._status = {
            "running": False,
            "interval_minutes": self.interval_seconds // 60,
            "cities": len(SUPPORTED_CITIES),
            "last_started_at": None,
            "last_completed_at": None,
            "last_success_count": 0,
            "last_saved_count": 0,
            "last_duplicate_count": 0,
            "last_failure_count": 0,
            "last_errors": [],
        }

    def collect_once(self):
        started = datetime.now(timezone.utc).isoformat(timespec="seconds")
        successes, saved, duplicates, failures, errors = 0, 0, 0, 0, []
        with self._lock:
            self._status["last_started_at"] = started
        # A single multi-location request replaces ten separate forecast calls.
        # This substantially reduces pressure on the free Open-Meteo endpoint.
        try:
            forecasts = self.weather_service.by_coordinates_batch([
                {**city, "country": "India"} for city in SUPPORTED_CITIES
            ])
            by_name = {item.get("location", {}).get("name"): item for item in forecasts}
            for city in SUPPORTED_CITIES:
                weather = by_name.get(city["name"])
                if not weather:
                    failures += 1
                    errors.append({"city": city["name"], "error": "No forecast returned for this city."})
                    continue
                saved_result = self.save_snapshot(weather)
                successes += 1
                if saved_result is True:
                    saved += 1
                elif saved_result is False:
                    duplicates += 1
        except Exception as exc:
            # Keep the collector alive; the next scheduled run can recover.
            failures = len(SUPPORTED_CITIES)
            errors = [{"city": "All cities", "error": str(exc)[:240]}]
        with self._lock:
            self._status.update({
                "last_completed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                # Success means the provider request completed; saved and
                # duplicate counts describe what happened in the database.
                "last_success_count": successes,
                "last_saved_count": saved,
                "last_duplicate_count": duplicates,
                "last_failure_count": failures,
                "last_errors": errors,
            })
        return self.status()

    def status(self):
        with self._lock:
            return dict(self._status)

    def start(self):
        if self._thread and self._thread.is_alive():
            return False
        self._stop_event.clear()
        with self._lock:
            self._status["running"] = True
        self._thread = Thread(target=self._run, name="mausamvani-multi-city-collector", daemon=True)
        self._thread.start()
        return True

    def _run(self):
        # Collect once at startup, then repeat every 30 minutes.
        while not self._stop_event.is_set():
            self.collect_once()
            if self._stop_event.wait(self.interval_seconds):
                break
        with self._lock:
            self._status["running"] = False

    def stop(self):
        self._stop_event.set()
