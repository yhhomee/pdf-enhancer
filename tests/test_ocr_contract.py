from types import SimpleNamespace

import numpy as np
from PIL import Image
import pytest

from prototype.ocr_rapid import LocalOCR, parse_result


BOX = [[10, 10], [100, 10], [100, 30], [10, 30]]


def response(boxes=None, texts=None, scores=None):
    return SimpleNamespace(boxes=boxes, txts=texts, scores=scores)


@pytest.mark.parametrize("raw", [response(), response([], [], []),
                                      response(np.empty((0, 4, 2)), (), ())])
def test_empty_success_is_no_text(raw):
    assert parse_result(raw, (200, 100)).status == "no_text"


def test_missing_confidence_stays_unknown():
    result = parse_result(response([BOX], ["中文 English"], None), (200, 100))
    assert result.status == "ok"
    assert result.lines[0].score is None
    assert result.lines[0].reading_order == 0


@pytest.mark.parametrize("raw", [
    None, {}, response(None, ["lost"], None), response([BOX], [], []),
    response([BOX], ["line"], []), response(None, None, [0.9]),
    response([BOX], "line", [0.9]), response([BOX], ["a\nb"], [0.9]),
    response([[[0, 0], [1, 1]]], ["bad"], [0.9]),
    response([[[10, 10], [100, 10], [100, float('nan')], [10, 30]]], ["bad"], [0.9]),
    response([[[10, 10], [300, 10], [300, 30], [10, 30]]], ["bad"], [0.9]),
    response([BOX], ["line"], [float('nan')]), response([BOX], ["line"], [1.1]),
    response([BOX[::-1]], ["bad"], [0.9]),
])
def test_malformed_response_never_becomes_blank(raw):
    result = parse_result(raw, (200, 100))
    assert result.status == "failed"
    assert result.error


def test_inference_exception_is_failed(tmp_path):
    path = tmp_path / "valid.png"
    Image.new("RGB", (200, 100), "white").save(path)
    ocr = LocalOCR.__new__(LocalOCR)
    ocr.params, ocr.models = {}, {}
    def broken(_):
        raise RuntimeError("inference failed")
    ocr.engine = broken
    result = ocr.recognize(path)
    assert result.status == "failed"
    assert "inference failed" in result.error


def test_missing_models_do_not_trigger_download(monkeypatch, tmp_path):
    monkeypatch.setattr("prototype.ocr_rapid.metadata.distribution",
                        lambda _: SimpleNamespace(version="3.10.0", locate_file=lambda _: tmp_path))
    with pytest.raises(FileNotFoundError, match="no download attempted"):
        LocalOCR()
