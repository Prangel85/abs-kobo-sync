"""The web page follows the browser's language, and no text is left untranslated."""
import ast
import os
import re
import shutil

import pytest

import abskobo
from abskobo.app import create_app
from abskobo.config import Config
from abskobo.i18n import IT

HERE = os.path.dirname(abskobo.__file__)


@pytest.mark.parametrize("header,lang", [
    ("it-IT,it;q=0.9,en;q=0.8", "it"), ("it", "it"), ("en-US,en;q=0.9,it;q=0.5", "en"),
    ("de-DE,de;q=0.9,it;q=0.5", "it"), ("fr", "en"), ("*", "en"), ("", "en"), (None, "en")])
def test_browser_language(tmp_path, header, lang):
    app = create_app(Config(abs_url="http://127.0.0.1:9", public_url="http://k.test", data_dir=str(tmp_path),
                            kepubify=shutil.which("true"), auth_header="X-User"))
    headers = {"X-User": "<b>x</b>", **({"Accept-Language": header} if header is not None else {})}
    client = app.test_client()
    page = client.get("/", headers=headers).get_data(as_text=True)
    assert '<html lang="%s">' % lang in page
    assert {"en": "API key", "it": "Chiave API"}[lang] in page
    assert "<strong>&lt;b&gt;x&lt;/b&gt;</strong>" in page  # the name coming from the proxy is escaped
    page = client.post("/login", headers=headers, follow_redirects=True).get_data(as_text=True)
    assert {"en": "had expired", "it": "era scaduta"}[lang] in page


def used_texts():
    for name in os.listdir(os.path.join(HERE, "templates")):
        with open(os.path.join(HERE, "templates", name)) as f:
            yield from re.findall(r'\bt\("([^"]+)"\)', f.read())
    with open(os.path.join(HERE, "web.py")) as f:
        tree = ast.parse(f.read())
    constants = {n.targets[0].id: n.value.value for n in tree.body
                 if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)}
    for call in ast.walk(tree):
        if isinstance(call, ast.Call) and getattr(call.func, "id", "") == "t":
            arg = call.args[0]
            for part in (arg.body, arg.orelse) if isinstance(arg, ast.IfExp) else (arg,):
                yield part.value if isinstance(part, ast.Constant) else constants[part.id]


def test_every_text_is_translated():
    assert set(used_texts()) == set(IT)
    assert all(a.count("%s") == b.count("%s") and a.count("<strong>") == b.count("<strong>") for a, b in IT.items())
