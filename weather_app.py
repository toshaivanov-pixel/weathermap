"""Консольное приложение для получения текущей погоды из OpenWeather."""

import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv


load_dotenv()
API_KEY = os.getenv("API_KEY")

GEOCODING_URL = "https://api.openweathermap.org/geo/1.0/direct"
WEATHER_URL = "https://api.openweathermap.org/data/2.5/weather"
CACHE_FILE = Path("weather_cache.json")
MAX_RETRIES = 3
CACHE_MAX_AGE = timedelta(hours=3)


class WeatherError(Exception):
    """Ошибка, которую можно показать пользователю без трейсбека."""


def _check_api_key() -> str:
    """Проверяет, что ключ задан в файле .env."""
    if not API_KEY:
        raise WeatherError(
            "API-ключ не найден. Добавьте API_KEY=ваш_ключ в файл .env."
        )
    return API_KEY


def _request(url: str, params: dict[str, Any]) -> dict[str, Any] | list[dict[str, Any]]:
    """Выполняет GET-запрос с повторами для временных сбоев и ошибки 429."""
    params["appid"] = _check_api_key()

    for attempt in range(MAX_RETRIES + 1):
        try:
            response = requests.get(url, params=params, timeout=10)
        except requests.RequestException:
            if attempt == MAX_RETRIES:
                raise WeatherError("Не удалось подключиться к сервису погоды.") from None

            delay = 2**attempt
            print(f"Сетевая ошибка. Повтор через {delay} сек.")
            time.sleep(delay)
            continue

        if response.status_code == 200:
            try:
                return response.json()
            except ValueError:
                raise WeatherError("Сервис вернул ответ в неизвестном формате.") from None

        if response.status_code in (429,) or 500 <= response.status_code < 600:
            if attempt < MAX_RETRIES:
                delay = 2**attempt
                print(f"Сервис временно недоступен. Повтор через {delay} сек.")
                time.sleep(delay)
                continue

        if response.status_code == 401:
            raise WeatherError(
                "Неверный или ещё не активированный API-ключ OpenWeather. "
                "Проверьте значение API_KEY в .env."
            )
        if response.status_code == 429:
            raise WeatherError("Превышен лимит запросов OpenWeather. Попробуйте позже.")

        raise WeatherError(f"Ошибка OpenWeather: HTTP {response.status_code}.")

    raise WeatherError("Не удалось получить ответ от сервиса погоды.")


def get_coordinates(city: str) -> tuple[float, float]:
    """Возвращает широту и долготу первого найденного города."""
    city = city.strip()
    if not city:
        raise WeatherError("Название города не должно быть пустым.")

    data = _request(
        GEOCODING_URL,
        {"q": city, "limit": 1, "lang": "ru"},
    )
    if not isinstance(data, list) or not data:
        raise WeatherError(f"Город «{city}» не найден.")

    location = data[0]
    try:
        return float(location["lat"]), float(location["lon"])
    except (KeyError, TypeError, ValueError):
        raise WeatherError("Сервис вернул неполные координаты города.") from None


def get_weather_by_coordinates(lat: float, lon: float) -> dict[str, Any]:
    """Получает текущую погоду по координатам в градусах Цельсия."""
    data = _request(
        WEATHER_URL,
        {"lat": lat, "lon": lon, "units": "metric", "lang": "ru"},
    )
    if not isinstance(data, dict):
        raise WeatherError("Сервис вернул данные погоды в неизвестном формате.")
    return data


def save_cache(city: str, lat: float, lon: float, weather: dict[str, Any]) -> None:
    """Сохраняет последний успешный ответ для просмотра без сети."""
    cache = {
        "city": city,
        "lat": lat,
        "lon": lon,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "weather": weather,
    }
    try:
        CACHE_FILE.write_text(
            json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except OSError:
        print("Не удалось сохранить кэш погоды.")


def get_fresh_cache() -> dict[str, Any] | None:
    """Возвращает кэш, если его возраст не превышает трёх часов."""
    try:
        cache = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        fetched_at = datetime.fromisoformat(cache["fetched_at"])
        if fetched_at.tzinfo is None:
            fetched_at = fetched_at.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) - fetched_at <= CACHE_MAX_AGE:
            return cache
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None
    return None


def print_weather(city: str, weather: dict[str, Any]) -> None:
    """Печатает погоду в требуемом читаемом формате."""
    try:
        temperature = weather["main"]["temp"]
        description = weather["weather"][0]["description"]
    except (KeyError, IndexError, TypeError):
        raise WeatherError("В ответе сервиса нет температуры или описания погоды.") from None

    print(f"Погода в {city}: {temperature:.1f}°C, {description}")


def show_cache_if_requested() -> None:
    """Предлагает показать свежий кэш после сетевой ошибки."""
    cache = get_fresh_cache()
    if not cache:
        return

    answer = input("Есть кэш не старше 3 часов. Показать его? (д/н): ").strip().lower()
    if answer in {"д", "да", "y", "yes"}:
        try:
            print_weather(str(cache["city"]), cache["weather"])
        except WeatherError as error:
            print(f"Ошибка кэша: {error}")


def weather_for_city() -> None:
    """Запрашивает город, получает погоду и обновляет кэш."""
    city = input("Введите город: ").strip()
    try:
        lat, lon = get_coordinates(city)
        weather = get_weather_by_coordinates(lat, lon)
        print_weather(city, weather)
        save_cache(city, lat, lon, weather)
    except WeatherError as error:
        print(f"Ошибка: {error}")
        if "подключиться" in str(error).lower():
            show_cache_if_requested()


def weather_for_coordinates() -> None:
    """Запрашивает координаты, получает погоду и обновляет кэш."""
    try:
        lat = float(input("Введите широту: ").strip().replace(",", "."))
        lon = float(input("Введите долготу: ").strip().replace(",", "."))
        weather = get_weather_by_coordinates(lat, lon)
        city = str(weather.get("name") or f"координаты {lat}, {lon}")
        print_weather(city, weather)
        save_cache(city, lat, lon, weather)
    except ValueError:
        print("Ошибка: широта и долгота должны быть числами.")
    except WeatherError as error:
        print(f"Ошибка: {error}")
        if "подключиться" in str(error).lower():
            show_cache_if_requested()


def main() -> None:
    """Запускает меню консольного приложения."""
    print("Приложение погоды OpenWeather")
    while True:
        print("\n1 — по городу\n2 — по координатам\n0 — выход")
        choice = input("Выберите режим: ").strip()
        if choice == "1":
            weather_for_city()
        elif choice == "2":
            weather_for_coordinates()
        elif choice == "0":
            print("До свидания!")
            return
        else:
            print("Неизвестный режим. Введите 1, 2 или 0.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nРабота программы завершена.")
