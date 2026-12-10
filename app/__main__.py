"""Start the server with the HOST and PORT from the environment or .env:  python -m app"""

import logging

import uvicorn

from app.auth import ensure_api_key
from app.config import get_settings


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    s = get_settings()
    ensure_api_key(s)  # never listen on the network without a key
    uvicorn.run("app.main:app", host=s.host, port=s.port, proxy_headers=True)


if __name__ == "__main__":
    main()
