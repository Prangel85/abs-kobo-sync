"""Languages of the web page. English is the source; the browser's preference picks the translation."""
from flask import request

IT = {
    # login.html
    "Audiobookshelf on your Kobo": "Audiobookshelf sul Kobo",
    "Sign in": "Entra",
    "You need an Audiobookshelf API key. An administrator creates it in the settings, under API Keys, choosing the "
    "user whose books should be synced.":
        "Serve una chiave API di Audiobookshelf. La crea un amministratore nelle impostazioni, alla voce Chiavi API, "
        "scegliendo l'utente di cui sincronizzare i libri.",
    "You are already signed in as <strong>%s</strong>. The key is only needed this once, to link you to your "
    "Audiobookshelf user.":
        "Hai già effettuato l'accesso come <strong>%s</strong>. La chiave serve solo questa volta, per abbinarti al "
        "tuo utente di Audiobookshelf.",
    "API key": "Chiave API",
    # home.html
    "Books to sync": "Libri da sincronizzare",
    "Only these collections": "Solo queste collezioni",
    "There are no collections in Audiobookshelf. Create one, for instance “Kobo”, and reload this page.":
        "In Audiobookshelf non ci sono collezioni. Creane una, per esempio «Kobo», e ricarica la pagina.",
    "Collection no longer available": "Collezione non più presente",
    "(while it is selected, no book is removed from the Kobo)":
        "(finché è scelta, nessun libro viene tolto dal Kobo)",
    "The whole library": "Tutta la libreria",
    "Show collections as shelves on the Kobo": "Mostra le collezioni come scaffali sul Kobo",
    "Your Kobos": "I tuoi Kobo",
    "Switch user": "Cambia utente",
    "Sign out": "Esci",
    "Last sync %s": "Ultimo sync %s",
    "Books: %s": "Libri: %s",
    "Never synced yet.": "Non ha ancora sincronizzato.",
    "How to connect it": "Come collegarlo",
    "Connect the Kobo to a computer and open the hidden file <strong>.kobo/Kobo/Kobo eReader.conf</strong>. Under "
    "<strong>[OneStoreServices]</strong> replace the <strong>api_endpoint</strong> line with this one:":
        "Collega il Kobo al computer e apri il file nascosto <strong>.kobo/Kobo/Kobo eReader.conf</strong>. Sotto "
        "<strong>[OneStoreServices]</strong> sostituisci la riga <strong>api_endpoint</strong> con questa:",
    "Anyone who has this address can download your books: do not share it. To undo it, set the line back to "
    "api_endpoint=https://storeapi.kobo.com":
        "Chi ha questo indirizzo può scaricare i tuoi libri: non condividerlo. Per tornare indietro rimetti "
        "api_endpoint=https://storeapi.kobo.com",
    "What to sync": "Cosa sincronizzare",
    "Save": "Salva",
    "Komga books to sync": "Libri di Komga da sincronizzare",
    "read list, books: %s": "lista di lettura, libri: %s",
    "collection, series: %s": "collezione, serie: %s",
    "whole library": "libreria intera",
    "There is nothing to choose in Komga yet.": "In Komga non c'è ancora niente da scegliere.",
    "Not available right now": "Al momento non disponibile",
    "Comics take a lot of space on the Kobo: a read list or a collection is usually better than a whole library.":
        "I fumetti occupano molto spazio sul Kobo: di solito una lista di lettura o una collezione è meglio di una "
        "libreria intera.",
    "Connected. Choose what to sync under “What to sync” of each Kobo.":
        "Collegato. Scegli cosa sincronizzare in «Cosa sincronizzare» di ogni Kobo.",
    "Disconnect Komga": "Scollega Komga",
    "To sync the books and comics you have in Komga too, create an API key in Komga, in your account settings, "
    "and paste it here.":
        "Per sincronizzare anche libri e fumetti di Komga, crea una chiave API in Komga, nelle impostazioni del tuo "
        "account, e incollala qui.",
    "Komga API key": "Chiave API di Komga",
    "Connect": "Collega",
    "Komga does not accept this key.": "Komga non accetta questa chiave.",
    "Komga no longer accepts your key. Disconnect it and enter a new one.":
        "Komga non accetta più la tua chiave. Scollegalo e inseriscine una nuova.",
    "Komga is not responding. Check that it is running and that KOMGA_URL is correct.":
        "Komga non risponde. Controlla che sia acceso e che KOMGA_URL sia corretto.",
    "Komga connected. Now choose what to sync for each Kobo.":
        "Komga collegato. Ora scegli cosa sincronizzare per ogni Kobo.",
    "Komga disconnected. Its books will leave the Kobo at the next sync.":
        "Komga scollegato. I suoi libri spariranno dal Kobo al prossimo sync.",
    "Compatibility": "Compatibilità",
    "Compatibility with firmware 6 and newer": "Compatibilità con il firmware 6 e successivi",
    "Turn it on if sync stops at “Checking for updates”. Requests to the Kobo store then go through this server "
    "instead of being redirected. Not needed on firmware 4.":
        "Attivala se il sync si ferma alla ricerca di aggiornamenti («Checking for updates»). Le richieste allo store "
        "Kobo passeranno da questo server invece di essere reindirizzate. Con il firmware 4 non serve.",
    "Send the books removed on the Kobo again (%s)": "Rimanda i libri tolti dal Kobo (%s)",
    "Unpair": "Scollega",
    "The address stops working at once. Your books in Audiobookshelf are not affected.":
        "L'indirizzo smette subito di funzionare. I libri in Audiobookshelf non cambiano.",
    "Unpair this Kobo": "Scollega questo Kobo",
    "Add a Kobo": "Aggiungi un Kobo",
    "Name": "Nome",
    "Add": "Aggiungi",
    # messages
    "This page had expired, please try again.": "La pagina era scaduta, riprova.",
    "Audiobookshelf does not accept this key.": "Audiobookshelf non accetta questa chiave.",
    "Audiobookshelf no longer accepts your key. Sign out and enter a new one.":
        "Audiobookshelf non accetta più la tua chiave. Esci e inseriscine una nuova.",
    "Audiobookshelf is not responding. Check that it is running and that ABS_URL is correct.":
        "Audiobookshelf non risponde. Controlla che sia acceso e che ABS_URL sia corretto.",
    "Choose at least one collection, or the whole library.":
        "Scegli almeno una collezione, oppure tutta la libreria.",
    "Kobo added. Now copy the line to the reader.": "Kobo aggiunto. Ora copia la riga nel lettore.",
    "Saved. Changes will arrive at the next sync.": "Salvato. Le modifiche arrivano al prossimo sync.",
    "The removed books will come back at the next sync.": "I libri tolti torneranno al prossimo sync.",
    "Kobo unpaired. Put the original address back on the reader.":
        "Kobo scollegato. Rimetti l'indirizzo originale nel lettore.",
}
TRANSLATIONS = {"en": {}, "it": IT}


def language():
    return request.accept_languages.best_match(list(TRANSLATIONS), default="en")


def t(text):
    return TRANSLATIONS[language()].get(text, text)
