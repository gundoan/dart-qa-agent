from dart_qa.chunking import chunk_lines, split_long


def test_short_lines_stay_in_one_chunk():
    assert chunk_lines(["가. 개요", "당사는 전자 회사입니다."]) == ["가. 개요\n당사는 전자 회사입니다."]


def test_chunks_respect_the_limit_and_keep_every_line():
    lines = [f"{i:03d}번째 문장은 길이를 맞추려고 조금 길게 씁니다." for i in range(100)]
    chunks = chunk_lines(lines, max_chars=200, overlap=60)
    assert len(chunks) > 1
    assert all(len(c) <= 200 for c in chunks)
    joined = "\n".join(chunks)
    assert all(line in joined for line in lines)


def test_next_chunk_starts_with_the_end_of_the_previous_one():
    lines = [f"문장 {i:02d}입니다." for i in range(30)]  # 한 줄 9자
    chunks = chunk_lines(lines, max_chars=50, overlap=20)
    for prev, nxt in zip(chunks, chunks[1:]):
        last_two = "\n".join(prev.split("\n")[-2:])  # 9 + 1 + 9 = 19자 <= 20자
        assert nxt.startswith(last_two)


def test_overlap_is_dropped_when_the_next_piece_would_not_fit():
    chunks = chunk_lines(["짧은 줄", "가" * 50], max_chars=50, overlap=20)
    assert chunks == ["짧은 줄", "가" * 50]


def test_long_line_is_split_into_sentences():
    # 원문처럼 문장 사이 공백이 빠진 경우('있습니다.또한')도 나눈다.
    line = "매출이 늘었습니다.또한 영업이익도 늘었습니다. 순이익은 줄었습니다."
    assert split_long(line, max_chars=20) == ["매출이 늘었습니다.", "또한 영업이익도 늘었습니다.", "순이익은 줄었습니다."]


def test_sentence_without_breaks_is_cut_by_length():
    pieces = split_long("가" * 45, max_chars=20)
    assert pieces == ["가" * 20, "가" * 20, "가" * 5]


def test_decimal_points_are_not_sentence_ends():
    line = "매출은 10.9% 늘었습니다. " + "가" * 30
    assert split_long(line, max_chars=30)[0] == "매출은 10.9% 늘었습니다."
