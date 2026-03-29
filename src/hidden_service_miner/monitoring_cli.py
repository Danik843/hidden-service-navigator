from __future__ import annotations

import argparse
import time
from datetime import UTC, date, datetime, timedelta

from .config import load_config
from .monitoring import run_monitoring_cycle


def _next_run_delay(run_time: str) -> float:
    hour_text, minute_text = run_time.split(":", maxsplit=1)
    now = datetime.now(UTC)
    target = now.replace(hour=int(hour_text), minute=int(minute_text), second=0, microsecond=0)
    if target <= now:
        target = target + timedelta(days=1)
    return max((target - now).total_seconds(), 1.0)


def main() -> None:
    parser = argparse.ArgumentParser(description="Ежедневный мониторинг типовых услуг")
    parser.add_argument("--run-date", help="Дата запуска в формате YYYY-MM-DD")
    parser.add_argument("--watch", action="store_true", help="Запускать мониторинг по расписанию каждый день")
    args = parser.parse_args()

    config = load_config()
    if args.watch:
        while True:
            run_monitoring_cycle(config=config)
            time.sleep(_next_run_delay(config.monitoring_run_time))
    run_day = date.fromisoformat(args.run_date) if args.run_date else None
    run_monitoring_cycle(config=config, run_date=run_day)


if __name__ == "__main__":
    main()
