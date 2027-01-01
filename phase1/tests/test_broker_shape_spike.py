"""The shape script prints field names and value types only, never a value. Nothing reaches a broker."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "spikes"))
import broker_shape_spike as spike  # noqa: E402


def test_shape_keeps_names_and_types_and_no_values():
    raw = {"pnl": 12.5, "NSE:BEL": 1, "rows": [{"a": "secret-value", "ok": True, "n": None}], "empty": []}
    shaped = spike.shape(raw)
    assert shaped == {"pnl": "float", "<key>": "int",
                      "rows": [{"a": "str", "ok": "bool", "n": "NoneType"}], "empty": []}
    assert "secret-value" not in json.dumps(shaped)


def test_list_shape_merges_fields_of_every_item():
    assert spike.shape([{"a": 1}, {"b": "x"}]) == [{"a": "int", "b": "str"}]


def test_document_of_a_tool_result_is_the_structured_content_or_the_text_json():
    assert spike.document({"structuredContent": {"a": 1}}) == {"a": 1}
    assert spike.document({"content": [{"type": "text", "text": '{"b": 2}'}]}) == {"b": 2}
    assert spike.document({"content": [{"type": "text", "text": "not json"}]}) == "not json"
    assert spike.document({"isError": True, "content": []}) is None


def test_the_script_makes_only_read_calls():
    calls = [(tool, args) for _, _, tool, args in spike.CALLS]
    assert not [c for c in calls if c[1].get("mode") in ("place", "modify", "cancel", "create", "delete",
                                                         "logout", "permissions")]
    for tool, args in calls:
        assert tool.startswith("get-") or args.get("mode") in ("margins", "positions", "profile", "list",
                                                               "all_trades", "holdings", "get")
