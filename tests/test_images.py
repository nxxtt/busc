import pytest

from busc.images import QueryInput, detect_query, looks_like_image, read_image
from busc.models import InvalidImage, UsageError

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


def test_looks_like_image(tmp_path):
    img = tmp_path / "foto.png"
    img.write_bytes(PNG)
    assert looks_like_image(str(img)) is True
    assert looks_like_image(img.as_uri()) is True
    assert looks_like_image(str(tmp_path / "nao_existe.png")) is True
    assert looks_like_image("foto.png") is True
    assert looks_like_image((tmp_path / "sumiu.jpg").as_uri()) is True
    nota = tmp_path / "nota.txt"
    nota.write_text("x")
    assert looks_like_image(nota.as_uri()) is True
    assert looks_like_image(str(nota)) is False
    assert looks_like_image("busca reversa") is False
    assert looks_like_image("   ") is False


def test_detect_query(tmp_path):
    assert detect_query("  busca reversa ") == QueryInput(text="busca reversa")
    img = tmp_path / "foto.jpg"
    img.write_bytes(b"\xff\xd8\xff" + b"0" * 10)
    assert detect_query(str(img)) == QueryInput(image=img)
    assert detect_query(img.as_uri()) == QueryInput(image=img)
    with pytest.raises(InvalidImage, match="não encontrado"):
        detect_query(str(tmp_path / "sumiu.png"))
    with pytest.raises(InvalidImage, match="não encontrado"):
        detect_query((tmp_path / "sumiu.png").as_uri())
    with pytest.raises(InvalidImage, match="não encontrado"):
        detect_query("foto.png")
    with pytest.raises(InvalidImage, match="não encontrado"):
        detect_query("relatorios/grafico.png")
    with pytest.raises(UsageError):
        detect_query("   ")
    assert detect_query("versão 2.0") == QueryInput(text="versão 2.0")
    nota = tmp_path / "nota.txt"
    nota.write_text("x")
    assert detect_query(nota.as_uri()) == QueryInput(image=nota)


def test_read_image_assinaturas_e_limites(tmp_path, monkeypatch):
    png = tmp_path / "a.png"
    png.write_bytes(PNG)
    assert read_image(png) == ("image/png", PNG)
    for nome, dados, mime in [
        ("a.jpg", b"\xff\xd8\xff\xe0" + b"0" * 8, "image/jpeg"),
        ("a.gif", b"GIF89a" + b"0" * 8, "image/gif"),
        ("a.webp", b"RIFF" + b"\x00" * 4 + b"WEBP" + b"0" * 8, "image/webp"),
    ]:
        p = tmp_path / nome
        p.write_bytes(dados)
        assert read_image(p) == (mime, dados)
    ruim = tmp_path / "b.png"
    ruim.write_bytes(b"nao e imagem")
    with pytest.raises(InvalidImage, match="não é uma imagem"):
        read_image(ruim)
    monkeypatch.setattr("busc.images.MAX_IMAGE_BYTES", 10)
    with pytest.raises(InvalidImage, match="maior que"):
        read_image(png)
    with pytest.raises(InvalidImage, match="não encontrado"):
        read_image(tmp_path / "sumiu.png")
