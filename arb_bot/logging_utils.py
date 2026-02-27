from __future__ import annotations

import logging
from pathlib import Path


def setup_logging(log_dir: str) -> None:
    path = Path(log_dir)
    path.mkdir(parents=True, exist_ok=True)

    log_format = "%(asctime)s %(levelname)s %(name)s - %(message)s"
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()

    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter(log_format))
    root.addHandler(console)

    file_handler = logging.FileHandler(path / "bot.log")
    file_handler.setFormatter(logging.Formatter(log_format))
    root.addHandler(file_handler)

