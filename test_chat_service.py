import unittest
from services.chat_service import answer_weather_question

class ChatServiceTests(unittest.TestCase):
    def setUp(self):
        self.weather = {
            "location": {"name": "Bhopal"},
            "current": {
                "temperature_2m": 28, "apparent_temperature": 30,
                "relative_humidity_2m": 60, "wind_speed_10m": 12,
                "precipitation": 0
            },
            "hourly": {"precipitation_probability": [10, 20, 30]}
        }

    def test_answer_uses_current_weather(self):
        answer = answer_weather_question("temperature?", self.weather)
        self.assertIn("28", answer)
        self.assertIn("Bhopal", answer)

    def test_hindi_answer(self):
        answer = answer_weather_question("मौसम कैसा है?", self.weather, "hi")
        self.assertIn("Bhopal", answer)

    def test_clothing_questions_have_distinct_answers(self):
        wear = answer_weather_question("What should I wear today?", self.weather)
        jacket = answer_weather_question("Do I need a jacket?", self.weather)
        jeans = answer_weather_question("Is it too hot for jeans?", self.weather)
        clothes = answer_weather_question("What clothes are suitable for this weather?", self.weather)
        self.assertIn("Clothing suggestion", wear)
        self.assertIn("jacket", jacket.lower())
        self.assertIn("jeans", jeans.lower())
        self.assertIn("Weather-suitable clothing", clothes)
        self.assertEqual(len({wear, jacket, jeans, clothes}), 4)

    def test_missing_weather(self):
        answer = answer_weather_question("weather?", None)
        self.assertIn("search for a city", answer)

if __name__ == "__main__":
    unittest.main()
