from __future__ import annotations

import argparse
import time
from datetime import UTC, datetime
from pathlib import Path

from .config import load_config
from .dialog_collector import collect_dialog_appeals, derive_bootstrap_count, write_dialog_batch
from .monitoring import run_monitoring_cycle
from .repository import SqlArtifactRepository


def _timestamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def _has_existing_runs(database_url: str) -> bool:
    repository = SqlArtifactRepository(database_url)
    repository.init_schema()
    try:
        return repository.get_latest_monitoring_run() is not None
    finally:
        repository.dispose()


def _collect_and_run(*, count: int, output_dir: Path) -> tuple[Path, dict[str, object]]:
    config = load_config()
    records = collect_dialog_appeals(limit=count)
    filename = output_dir / f"dialog-live-{_timestamp()}-{count}.json"
    write_dialog_batch(records, output_path=filename)
    summary = run_monitoring_cycle(config=config, actor="system:dialog_live")
    return filename, summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Сбор живых обращений из dialog.egov.kz и запуск мониторинга")
    parser.add_argument("--bootstrap-count", type=int, default=5000, help="Сколько обращений собрать при первом запуске")
    parser.add_argument("--hourly-count", type=int, default=100, help="Сколько обращений собирать каждый следующий час")
    parser.add_argument("--count", type=int, help="Точное количество обращений для одного запуска без авто-выбора bootstrap/hourly")
    parser.add_argument("--interval-minutes", type=int, default=60, help="Интервал между циклами в минутах")
    parser.add_argument("--watch", action="store_true", help="Повторять цикл по расписанию")
    args = parser.parse_args()

    config = load_config()
    output_dir = config.monitoring_daily_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    def run_once() -> None:
        if args.count is not None:
            count = args.count
        else:
            has_runs = _has_existing_runs(config.sqlalchemy_database_url)
            count = derive_bootstrap_count(
                has_existing_runs=has_runs,
                bootstrap_count=args.bootstrap_count,
                hourly_count=args.hourly_count,
            )
        batch_path, summary = _collect_and_run(count=count, output_dir=output_dir)
        print(
            f"Собрано {count} обращений в {batch_path.name}. "
            f"Устойчивых услуг: {len(summary.get('stable_services', []))}. "
            f"Свежих сигналов: {len(summary.get('fresh_signals', []))}. "
            f"Статус мониторинга: {summary.get('monitoring', {}).get('status', 'unknown')}."
        )

    if args.watch:
        while True:
            run_once()
            time.sleep(max(args.interval_minutes, 1) * 60)
    else:
        run_once()


if __name__ == "__main__":
    main()
