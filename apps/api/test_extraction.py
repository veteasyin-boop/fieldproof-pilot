"""Synthetic Hindi labels exercise the fixed mock format only."""

import pytest

from apps.api.main import MockExtractor


@pytest.mark.parametrize("index", range(200))
def test_mock_hindi(index: int) -> None:
    name = f"उत्पाद {index}"
    product = {"name": name, "messages": ["फसल की सुरक्षा", "अधिक उपज"]}
    lines = ["नमस्ते। क्या आप सहमत हैं?", "हाँ", f"क्या आप गाँव {index} में उपस्थित थे?"]
    attendance = ["yes", "unsure", "yes", "yes", "no"][index % 5]
    lines.append({"yes": "हाँ", "unsure": "याद नहीं", "no": "नहीं"}[attendance])
    named = index % 2 == 0 and attendance != "no"
    n = index % 3 if attendance != "no" else 0
    intent = ["yes", "no", "maybe"][index // 3 % 3] if attendance != "no" else "no"
    if attendance != "no":
        lines += [
            "कौन सा उत्पाद?",
            name if named else "पता नहीं",
            "क्या लाभ?",
            ", ".join(product["messages"][:n]) or "याद नहीं",
            "क्या आप इसे खरीदेंगे?",
            {"yes": "हाँ", "no": "नहीं", "maybe": "शायद"}[intent],
        ]
    lines += ["कोई शिकायत?", "नहीं"]
    result = MockExtractor().extract(lines, product, 0.8)
    assert result["attended"] == attendance
    assert result["intent"] == intent
    assert result["recall"] == named
    assert result["understanding"] == n / 2
    assert all(v in lines for v in result["evidence"])
