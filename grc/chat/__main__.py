"""Start the chat on this machine: ``python -m grc.chat`` then open http://127.0.0.1:8000."""

import logging
import os

import uvicorn

from grc.chat.app import create_app
from grc.reporting import IstFormatter


def main() -> None:
    console = logging.StreamHandler()
    console.setLevel(logging.INFO)
    console.setFormatter(IstFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[console])
    port = int(os.getenv("CHAT_PORT", "8000"))
    print(f"GRC automation chat: http://127.0.0.1:{port}")
    # 127.0.0.1 only: the page can start runs with the .env credentials.
    uvicorn.run(create_app(), host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
