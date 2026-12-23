import unittest
from services.weather_alert_service import generate_weather_alerts


class WeatherAlertServiceTests(unittest.TestCase):
    def make_weather(self, current=None, hourly=None):
        return {
            "location": {"name": "Bhopal", "country": "India"},
            "current": current or {"temperature_2m": 28, "wind_speed_10m": 12, "time": "2026-12-08T12:00"},
            "hourly": hourly or {"time": ["2026-12-08T12:00"], "temperature_2m": [28],
                                  "precipitation_probability": [0], "precipitation": [0], "weather_code": [0]},
        }

    def test_no_alerts_for_mild_conditions(self):
        result = generate_weather_alerts(self.make_weather())
        self.assertEqual(result["alert_count"], 0)

    def test_current_heat_and_wind_alerts(self):
        weather = self.make_weather(current={"temperature_2m": 41, "wind_speed_10m": 62, "time": "2026-12-08T12:00"})
        result = generate_weather_alerts(weather)
        self.assertEqual({a["type"] for a in result["alerts"]}, {"heat", "wind"})
        self.assertTrue(all(a["official_warning"] is False for a in result["alerts"]))

    def test_forecast_rain_and_thunderstorm_alerts(self):
        weather = self.make_weather(hourly={
            "time": ["2026-12-08T12:00", "2026-12-08T13:00"],
            "temperature_2m": [28, 29],
            "precipitation_probability": [10, 85],
            "precipitation": [0, 8.2],
            "weather_code": [0, 95],
        })
        result = generate_weather_alerts(weather)
        self.assertEqual({a["type"] for a in result["alerts"]}, {"rain", "thunderstorm"})
        rain = next(a for a in result["alerts"] if a["type"] == "rain")
        self.assertEqual(rain["severity"], "high")


if __name__ == "__main__":
    unittest.main()
