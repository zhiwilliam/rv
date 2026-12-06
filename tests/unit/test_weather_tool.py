from rv_tools.weather import weather_forecast_tool


def test_weather_tool_open_meteo():
    out = weather_forecast_tool("weather", {"origin": {"place": "San Francisco"}})
    assert out["field_status"]["summary"] in ("found", "uncertain")
    assert "answers" in out
