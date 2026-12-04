import json

from tools.device_info_collector.main import (
    collect_info,
    resolve_output_path,
    write_output,
)


def test_collect_info_has_required_inventory_fields():
    info = collect_info()
    assert info["platform"]
    assert info["hostname"]
    assert isinstance(info["logical_cpu_count"], int)
    assert isinstance(info["ram_total_bytes"], int)
    assert info["collected_at"]


def test_json_output_stays_in_artifacts_directory_and_is_readable(tmp_path):
    output = resolve_output_path("nested/device.json", "json", tmp_path)
    info = {"platform": "test", "hostname": "local"}
    write_output(info, output, "json")
    assert json.loads(output.read_text(encoding="utf-8")) == info
