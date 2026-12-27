"""A small EPUB with the awkward cases: entities, emoji, comments, ids, notes, non-linear chapters."""
import zipfile

CONTAINER = """<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>"""
OPF = """<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="u">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="u">{title}</dc:identifier><dc:title>{title}</dc:title>
<dc:language>it</dc:language><dc:creator>Autrice Prova</dc:creator><meta property="dcterms:modified">2024-01-01T00:00:00Z</meta></metadata>
<!-- commento --><manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
<item id="c1" href="Text/uno.xhtml" media-type="application/xhtml+xml"/><item id="c2" href="Text/due{space}.xhtml" media-type="application/xhtml+xml"/>
<item id="c3" href="Text/tre.xhtml" media-type="application/xhtml+xml"/></manifest>
<spine><itemref idref="nav" linear="no"/><itemref idref="c1"/><itemref idref="c2"/><itemref idref="c3"/></spine></package>"""
PAGE = """<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" "http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd">
<html xmlns="http://www.w3.org/1999/xhtml"><head><title>{t}</title></head><body id="corpo">
<!-- nota nascosta --><h1 id="h">{t}</h1>{body}</body></html>"""
HARD = """<p>Perch&eacute;&nbsp;no? Disse l&rsquo;uomo 🎉 e <em>poi <b>tacque</b></em>. Seconda frase, pi&ugrave; lunga! Terza?</p>
<div>testo nudo <span>dentro</span> coda. <!-- c --> Altro testo.<br/>A capo.<p>Annidato &amp; <a href="#h">link</a> fine.</p></div>
<ul><li>Primo punto.</li><li>Secondo punto. Con due frasi.</li></ul><p><img src="x.png" alt=""/></p><p>Dopo l'immagine.</p>"""


def make(path, title="Libro di prova", paragraphs=40, spaced=False):
    text = "".join("<p>Paragrafo %d del capitolo. Qui c'è una seconda frase abbastanza lunga da riempire la riga, "
                   "così la pagina si riempie davvero. E una terza!</p>\n" % i for i in range(paragraphs))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("OEBPS/content.opf", OPF.format(title=title, space="%20bis" if spaced else ""))
        z.writestr("OEBPS/nav.xhtml", '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><head>'
                   '<title>n</title></head><body><nav epub:type="toc"><ol><li><a href="Text/uno.xhtml">Uno</a></li>'
                   '<li><a href="Text/due.xhtml">Due</a></li><li><a href="Text/tre.xhtml">Tre</a></li></ol></nav></body></html>')
        z.writestr("OEBPS/Text/uno.xhtml", PAGE.format(t="Uno", body=HARD + text))
        z.writestr("OEBPS/Text/due bis.xhtml" if spaced else "OEBPS/Text/due.xhtml", PAGE.format(t="Due", body=text))
        z.writestr("OEBPS/Text/tre.xhtml", PAGE.format(t="Tre", body=text + HARD))
    return str(path)
