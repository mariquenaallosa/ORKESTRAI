import asyncio

import pytest
from httpx2 import ASGITransport, AsyncClient

from app import main
from app.captions import Caption, CaptionError, parse_srt

SRT = """\ufeff1
00:00:00,000 --> 00:00:02,500
<i>Hola</i> Aldisco

2
00:00:02,500 --> 00:00:05,000
Dos
líneas
"""


def test_parse_srt_reads_timed_lines():
    assert parse_srt(SRT) == [
        Caption(start=0, end=2.5, text="Hola Aldisco"),
        Caption(start=2.5, end=5, text="Dos\nlíneas"),
    ]


def test_parse_srt_accepts_windows_line_endings_and_dots():
    text = "1\r\n00:00:01.000 --> 00:00:02.000\r\nHi\r\n"
    assert parse_srt(text) == [Caption(start=1, end=2, text="Hi")]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "The subtitle file has no captions."),
        ("1\nnot a time\nHi\n", "Caption 1: invalid time line."),
        (
            "1\n00:00:02,000 --> 00:00:01,000\nHi\n",
            "Caption 1: it must end after it starts.",
        ),
        ("1\n00:00:01,000 --> 00:00:02,000\n\n", "Caption 1: it has no text."),
        (
            "1\n00:00:00,000 --> 00:00:02,000\nA\n\n2\n00:00:01,000 --> 00:00:03,000\nB\n",
            "Caption 2: it starts before caption 1 ends.",
        ),
        (
            "1\n00:00:00,000 --> 00:00:01,000\n" + "x" * 121 + "\n",
            "Caption 1: the text has more than 120 characters.",
        ),
    ],
)
def test_parse_srt_reports_clear_errors(text, message):
    with pytest.raises(CaptionError) as error:
        parse_srt(text)
    assert str(error.value) == message


def test_parse_srt_strips_tags_quickly_even_from_hostile_text():
    import time

    hostile = "<a" * 40_000
    started = time.monotonic()
    with pytest.raises(CaptionError):
        parse_srt(f"1\n00:00:00,000 --> 00:00:01,000\n{hostile}\n")
    assert time.monotonic() - started < 0.5
    text = '1\n00:00:00,000 --> 00:00:01,000\n<font color="#fff">Hola</font>\n'
    assert parse_srt(text)[0].text == "Hola"


def test_parse_srt_limits_the_number_of_captions():
    blocks = [
        f"{i + 1}\n00:00:{i // 10:02d},{(i % 10) * 100:03d} --> "
        f"00:00:{i // 10:02d},{(i % 10) * 100 + 50:03d}\nx\n"
        for i in range(201)
    ]
    with pytest.raises(CaptionError, match="at most 200 captions"):
        parse_srt("\n".join(blocks))


def upload(content: bytes, name="subs.srt"):
    async def go():
        transport = ASGITransport(app=main.app)
        async with AsyncClient(transport=transport, base_url="http://test") as http:
            return await http.post(
                "/creative/captions/parse", files={"file": (name, content)}
            )

    return asyncio.run(go())


def test_captions_endpoint_parses_an_uploaded_srt():
    response = upload(SRT.encode())
    assert response.status_code == 200
    assert response.json() == {
        "captions": [
            {"start": 0.0, "end": 2.5, "text": "Hola Aldisco"},
            {"start": 2.5, "end": 5.0, "text": "Dos\nlíneas"},
        ]
    }


def test_captions_endpoint_rejects_invalid_files():
    assert upload(b"1\nbad\nHi\n").json() == {"detail": "Caption 1: invalid time line."}
    assert upload(b"\xff\xfe\x00").status_code == 422
    assert upload(SRT.encode(), name="subs.txt").json() == {
        "detail": "Upload a .srt subtitle file."
    }
    too_big = upload(b"x" * (100 * 1024 + 1))
    assert too_big.status_code == 422
    assert too_big.json() == {"detail": "The subtitle file is larger than 100 KB."}
