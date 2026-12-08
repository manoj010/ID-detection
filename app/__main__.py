"""Start the server with the HOST and PORT from .env:  python -m app"""

import sys

import uvicorn

from app.auth import open_to_network_without_key
from app.config import get_settings


def main() -> None:
    s = get_settings()
    if open_to_network_without_key(s.host, s.api_key, s.allow_open_access):
        sys.exit(
            f"Refusing to listen on {s.host} without an API key: anyone on the network could read "
            "customers' documents. Set API_KEY in .env (or ALLOW_OPEN_ACCESS=true if this network is private)."
        )
    uvicorn.run("app.main:app", host=s.host, port=s.port)


if __name__ == "__main__":
    main()
