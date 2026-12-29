import io
import sys
from decimal import Decimal

import pytest
import transaction

from flattentool import cli, flatten
from flattentool.exceptions import FlattenToolValueError
from flattentool.json_input import BadlyFormedJSONError, JSONParser


@pytest.mark.parametrize(
    "options, data",
    [
        ([], b'{"main":[{"id":"one"},{"id":"two"}]}'),
        (["--root-is-list"], b'[{"id":"one"},{"id":"two"}]'),
        (["--xml"], b"<root><main><id>one</id></main><main><id>two</id></main></root>"),
        (["--json-lines"], b'{"id":"one"}\r\n{"id":"two"}'),
    ],
)
def test_flatten_stdin(monkeypatch, tmp_path, options, data):
    stdin = io.TextIOWrapper(io.BytesIO(data))
    monkeypatch.setattr(sys, "stdin", stdin)
    monkeypatch.setattr(
        sys,
        "argv",
        ["flatten-tool", "-v", "flatten", "-", "-f", "csv", "-o", str(tmp_path)]
        + options,
    )
    cli.main()
    assert not stdin.closed
    assert (tmp_path / "main.csv").read_bytes() == b"id\r\none\r\ntwo\r\n"


def test_json_lines_stream(monkeypatch):
    # Read the second record only once the first has been processed.
    seen = []
    parse = JSONParser.parse_json_dict

    def record(self, data, **kwargs):
        seen.append(data["id"])
        parse(self, data, **kwargs)

    class Stream(io.BytesIO):
        def __iter__(self):
            yield b'{"id":"one","amount":0.1234567890123456789}\n'
            assert seen == ["one"]
            yield '{"id":"α"}'.encode()

        def read(self, *args):
            pytest.fail("Read JSON Lines one record at a time")

    monkeypatch.setattr(JSONParser, "parse_json_dict", record)
    stream = Stream()
    parser = JSONParser(json_filename=stream, json_lines=True)
    assert not stream.closed
    assert seen == ["one", "α"]
    assert list(parser.main_sheet.lines)[0]["amount"] == Decimal(
        "0.1234567890123456789"
    )


@pytest.mark.parametrize("bad_line", [b"\n", b'{"id":', b"{} {}\n", b'{"id":"\xff"}'])
def test_json_lines_error(monkeypatch, tmp_path, bad_line):
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    stream = io.BytesIO(b'{"id":"one"}\n' + bad_line)
    pending = transaction.get()
    with pytest.raises(BadlyFormedJSONError, match="Line 2"):
        flatten(stream, json_lines=True, output_name=str(tmp_path / "out"))
    assert not stream.closed
    assert not list(tmp_path.iterdir())
    assert transaction.get() is pending


def test_json_lines_and_xml():
    with pytest.raises(FlattenToolValueError, match="XML"):
        flatten(io.BytesIO(), json_lines=True, xml=True)


def test_json_lines_file(tmp_path):
    source = tmp_path / "data.jsonl"
    source.write_bytes(
        b'{"id":"one","items":[{"id":"a"},{"id":"b"}]}\n' b'{"id":"two","extra":true}\n'
    )
    records = tmp_path / "data.json"
    records.write_bytes(b"[" + b",".join(source.read_bytes().splitlines()) + b"]")
    flatten(
        source,
        json_lines=True,
        output_name=str(tmp_path / "lines"),
        output_format="csv",
    )
    flatten(
        records,
        root_is_list=True,
        output_name=str(tmp_path / "array"),
        output_format="csv",
    )
    for name in ("main.csv", "items.csv"):
        assert (tmp_path / "lines" / name).read_bytes() == (
            tmp_path / "array" / name
        ).read_bytes()
