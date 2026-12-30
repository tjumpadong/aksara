import pythainlp

from aksara.retrieval.normalization import (
    ThaiLexicalProcessor,
    normalize_display_text,
)


def test_display_normalization_applies_nfc_and_collapses_whitespace() -> None:
    decomposed = "e\u0301   ข้อความ\n\tทดสอบ  "

    assert normalize_display_text(decomposed) == "\u00e9 ข้อความ ทดสอบ"


def test_thai_query_is_segmented_and_english_is_lowercased() -> None:
    processor = ThaiLexicalProcessor(engine="newmm")

    analysis = processor.analyze("ลาป่วย ต้องแจ้งหัวหน้างาน POLICY-2026")

    assert analysis.normalized_text == "ลาป่วย ต้องแจ้งหัวหน้างาน POLICY-2026"
    assert "ลาป่วย" in analysis.tokens
    assert "ต้อง" in analysis.tokens
    assert "policy-2026" in analysis.tokens
    assert analysis.lexical_text == " ".join(analysis.tokens)
    assert "POLICY" not in analysis.lexical_text


def test_identifiers_and_meaningful_separators_are_preserved() -> None:
    processor = ThaiLexicalProcessor(engine="newmm")

    analysis = processor.analyze("PUMP-001 ตรวจสอบ 1.2 POL/2026_01")

    assert "pump-001" in analysis.tokens
    assert "1.2" in analysis.tokens
    assert "pol/2026_01" in analysis.tokens


def test_chunk_and_query_use_the_same_lexical_transformation() -> None:
    processor = ThaiLexicalProcessor(engine="newmm")
    source = "ข้อความ  POLICY-001"

    chunk_analysis = processor.analyze(source)
    query_analysis = processor.analyze("  ข้อความ policy-001  ")

    assert chunk_analysis.lexical_text == query_analysis.lexical_text


def test_tokenizer_config_version_includes_engine_package_and_normalization() -> None:
    processor = ThaiLexicalProcessor(engine="newmm")

    assert "newmm" in processor.tokenizer_config_version
    assert pythainlp.__version__ in processor.tokenizer_config_version
    assert "nfc-collapse-v1" in processor.tokenizer_config_version


def test_empty_and_whitespace_text_produce_empty_lexical_field() -> None:
    processor = ThaiLexicalProcessor(engine="newmm")

    analysis = processor.analyze("   \n\t ")

    assert analysis.normalized_text == ""
    assert analysis.tokens == ()
    assert analysis.lexical_text == ""
