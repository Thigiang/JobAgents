"""Read KEY=value lines from a .env file (just enough for the tests; the app itself uses pydantic-settings)."""


def read_env(path) -> dict:
    values = {}
    for line in open(path):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip()
    return values
