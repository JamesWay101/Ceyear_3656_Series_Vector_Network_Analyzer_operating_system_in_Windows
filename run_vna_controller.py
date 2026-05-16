"""Executable entry point for PyInstaller builds."""

from __future__ import annotations

import sys
import tempfile


def run_self_test() -> int:
    from pathlib import Path

    from vna_controller.exporters import save_plot_jpg
    from vna_controller.scpi import SweepConfig, make_mock_measurement, parse_sdata, serialize_sdata

    config = SweepConfig(
        start_hz=1_000_000.0,
        stop_hz=10_000_000.0,
        points=11,
        power_dbm=-10.0,
        ifbw_hz=3000.0,
        s_parameter="S21",
    )
    data = make_mock_measurement(config)
    parsed = parse_sdata(serialize_sdata(data), config)
    if len(parsed.frequencies_hz) != config.points:
        return 2
    with tempfile.TemporaryDirectory() as temp_dir:
        jpg_path = Path(temp_dir) / "self_test.jpg"
        save_plot_jpg(jpg_path, data)
        if not jpg_path.exists() or jpg_path.stat().st_size <= 0:
            return 3
    return 0


def run() -> int:
    if "--self-test" in sys.argv:
        return run_self_test()

    from vna_controller.app import main

    main()
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
