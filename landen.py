"""De landen waarvoor wegdata wordt gemaakt, en losse proefgebieden die nooit vanzelf meegaan."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(only=""):
    """Alle landen, of alleen de genoemde. Een proefgebied zit er alleen bij als het wordt genoemd."""
    countries = json.loads((HERE / "regions.json").read_text())
    wanted = {code for code in (only or "").split(",") if code}
    if not wanted:
        return countries
    trials = [{**area, "trial": True} for area in json.loads((HERE / "proefgebieden.json").read_text())]
    return [country for country in countries + trials if country["country"] in wanted]
