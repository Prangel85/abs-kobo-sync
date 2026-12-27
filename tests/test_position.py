import os
import shutil
import subprocess

import pytest

from abskobo import position as P
from epubs import make

KEPUBIFY = os.environ.get("KEPUBIFY") or shutil.which("kepubify")
pytestmark = pytest.mark.skipif(not KEPUBIFY, reason="manca kepubify")


@pytest.fixture(scope="module")
def pair(tmp_path_factory):
    folder = tmp_path_factory.mktemp("epub")
    original = os.environ.get("TEST_EPUB") or make(folder / "a.epub")
    kepub = str(folder / "a.kepub.epub")
    subprocess.run([KEPUBIFY, "-o", kepub, original], check=True, capture_output=True)
    return original, kepub


def test_kepubify_non_tocca_il_testo(pair):
    with P.Epub(pair[0]) as o, P.Epub(pair[1]) as k:
        for i, section in enumerate(o.spine):
            j, _ = k.index_of(section["path"])
            a, b = ("".join("".join(t for _, _, t in P._texts(P._body(e.doc(n)))).split()) for e, n in ((o, i), (k, j)))
            assert a == b


def test_andata_e_ritorno_su_ogni_span(pair):
    checked = 0
    with P.Epub(pair[0]) as o, P.Epub(pair[1]) as k:
        for i, section in enumerate(o.spine):
            ids, starts = k.spans(k.index_of(section["path"])[0])
            length = o.length(i)
            for span, start in zip(ids, starts):
                index, chars = o.chars_at(o.cfi_at(i, start))
                assert (index, chars) == (i, min(start, length)), span
                checked += 1
    assert checked > 100


def test_percorso_completo(pair):
    if os.environ.get("TEST_EPUB"):
        pytest.skip("solo con l'EPUB di prova")
    for source, style in (("OEBPS/Text/due.xhtml", "full"), ("Text/due.xhtml", "opf")):
        cfi, fraction, found = P.kobo_to_abs(*pair, source, "kobo.10.2")
        assert found == style and 0.3 < fraction < 0.6
        back = P.abs_to_kobo(*pair, cfi, fraction, style)
        assert back["Location"]["Value"] == "kobo.10.2"
        assert back["Location"]["Source"] == source


def test_cfi_con_id_e_intervallo(pair):
    if os.environ.get("TEST_EPUB"):
        pytest.skip("solo con l'EPUB di prova")
    plain = P.abs_to_kobo(*pair, "epubcfi(/6/4!/4/4/1:0)", 0.1)
    ranged = P.abs_to_kobo(*pair, "epubcfi(/6/4[c1]!/4[cor^]po],/4/1:0,/4/3:5)", 0.1)
    assert plain == ranged
    assert plain == P.abs_to_kobo(*pair, "epubcfi(/6/4!/6[corpo],/4,/4/3:5)", 0.1)  # the ABS 3 form


@pytest.mark.parametrize("cfi", [None, "", "boh", "epubcfi(/6/99!/4)", "epubcfi()", 7])
def test_cfi_assente_o_rotto_usa_la_percentuale(pair, cfi):
    found = P.abs_to_kobo(*pair, cfi, 0.5)
    assert found["ProgressPercent"] == 50 and found["Location"]["Value"].startswith("kobo.")


def test_span_sconosciuto(pair):
    assert P.kobo_to_abs(*pair, "nessuno.xhtml", "kobo.1.1", 10) is None


def test_capitolo_senza_span(tmp_path):
    original, kepub = make(tmp_path / "s.epub", spaced=True), str(tmp_path / "s.kepub.epub")
    subprocess.run([KEPUBIFY, "-o", kepub, original], check=True, capture_output=True)
    cfi, fraction, _ = P.kobo_to_abs(original, kepub, "OEBPS/Text/due%20bis.xhtml", "kobo.1.1", 50)
    assert cfi.startswith("epubcfi(/6/6!/4/") and 0.4 < fraction < 0.6
    assert P.abs_to_kobo(original, kepub, cfi, fraction)["ContentSourceProgressPercent"] == 50


def test_copertina_aggiunta_da_kepubify(pair):
    if os.environ.get("TEST_EPUB"):
        pytest.skip("solo con l'EPUB di prova")
    assert P.kobo_to_abs(*pair, "OEBPS/kepubify-titlepage-dummy.xhtml", "kobo.1.1")[1] == 0
