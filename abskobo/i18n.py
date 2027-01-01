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
    "Last sync today at %s":
        "Ultimo sync oggi alle %s",
    "Last sync yesterday at %s":
        "Ultimo sync ieri alle %s",
    "book":
        "libro",
    "books":
        "libri",
    "empty":
        "vuoto",
    "Never synced yet. Three steps to connect it:":
        "Non ha ancora sincronizzato. Tre passi per collegarlo:",
    "Connect the Kobo to a computer and open the hidden file <strong>.kobo/Kobo/Kobo "
    "eReader.conf</strong>.":
        "Collega il Kobo al computer e apri il file nascosto <strong>.kobo/Kobo/Kobo "
        "eReader.conf</strong>.",
    "Under <strong>[OneStoreServices]</strong> replace the <strong>api_endpoint</strong> line with "
    "this one:":
        "Sotto <strong>[OneStoreServices]</strong> sostituisci la riga <strong>api_endpoint</strong> con"
        " questa:",
    "Save the file, eject the Kobo and start a sync on it.":
        "Salva il file, scollega il Kobo e avvia un sync dal lettore.",
    "What it syncs":
        "Cosa sincronizza",
    "Nothing":
        "Niente",
    "collection, books: %s":
        "collezione, libri: %s",
    "Change what to sync":
        "Cambia cosa sincronizzare",
    "Kobo settings":
        "Impostazioni del Kobo",
    "Connect it again":
        "Ricollegalo",
    "Only needed after resetting the Kobo.":
        "Serve solo dopo un ripristino del Kobo.",
    "Show the address":
        "Mostra l'indirizzo",
    "Save compatibility":
        "Salva compatibilità",
    "Connections":
        "Collegamenti",
    "Connected":
        "Collegato",
    "Disconnect":
        "Scollega",
    "Your choices for Komga are lost and its books leave the Kobo at the next sync.":
        "Perdi le scelte fatte per Komga e i suoi libri spariscono dal Kobo al prossimo sync.",
    "Last sync %s": "Ultimo sync %s",
    "Anyone who has this address can download your books: do not share it. To undo it, set the line back to "
    "api_endpoint=https://storeapi.kobo.com":
        "Chi ha questo indirizzo può scaricare i tuoi libri: non condividerlo. Per tornare indietro rimetti "
        "api_endpoint=https://storeapi.kobo.com",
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
    "Disconnect Komga": "Scollega Komga",
    "To sync the books and comics you have in Komga too, create an API key in Komga, in your account settings, "
    "and paste it here.":
        "Per sincronizzare anche libri e fumetti di Komga, crea una chiave API in Komga, nelle impostazioni del tuo "
        "account, e incollala qui.",
    "Komga API key": "Chiave API di Komga",
    "Connect": "Collega",
    "Komga does not accept this key.": "Komga non accetta questa chiave.",
    "Komga refused your key. Try again in a few minutes: your choices and books are safe. Only if it "
    "goes on, disconnect Komga, enter a new key and choose the lists again.":
        "Komga ha rifiutato la tua chiave. Riprova tra qualche minuto: le tue scelte e i tuoi libri sono al "
        "sicuro. Solo se continua, scollega Komga, inserisci una nuova chiave e scegli di nuovo gli elenchi.",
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
    "Source code": "Codice sorgente",
    "Delete my data": "Elimina i miei dati",
    "Deletes your keys, your Kobos and the reading positions stored here, at once and for good. Your books and your "
    "progress in Audiobookshelf and Komga are not affected.":
        "Elimina subito e per sempre le tue chiavi, i tuoi Kobo e le posizioni di lettura salvate qui. I libri e i "
        "progressi in Audiobookshelf e Komga non vengono toccati.",
    "Delete everything about me": "Elimina tutto ciò che mi riguarda",
    "Your data has been deleted. Put the original address back on your Kobos.":
        "I tuoi dati sono stati eliminati. Rimetti l'indirizzo originale nei tuoi Kobo.",
    # privacy.html
    "Privacy": "Privacy",
    "Who is responsible": "Chi è responsabile",
    "This is a private installation of abs-kobo-sync, free software. Whoever runs this server is responsible for the "
    "data on it. The authors of the software receive nothing.":
        "Questa è un'installazione privata di abs-kobo-sync, un software libero. Dei dati è responsabile chi gestisce "
        "questo server. Gli autori del software non ricevono nulla.",
    "Contact:": "Contatto:",
    "What is stored": "Cosa viene salvato",
    "Your Audiobookshelf user name and API key and, if you connect Komga, its API key.":
        "Il tuo nome utente e la tua chiave API di Audiobookshelf e, se colleghi Komga, la sua chiave API.",
    "If this site signs you in by itself, the user name it knows you by.":
        "Se questo sito ti fa entrare in automatico, il nome utente con cui ti conosce.",
    "For each Kobo: name, model, firmware, time of the last sync, books sent, reading position and reading "
    "statistics.":
        "Per ogni Kobo: nome, modello, firmware, ora dell'ultimo sync, libri inviati, posizione e statistiche di "
        "lettura.",
    "A technical log with times, book titles and Kobo names, without keys or IP addresses.":
        "Un registro tecnico con orari, titoli dei libri e nomi dei Kobo, senza chiavi né indirizzi IP.",
    "It is needed only to sync your books and your reading progress. There is no analytics, advertising or "
    "profiling.":
        "Serve solo a sincronizzare i tuoi libri e i tuoi progressi. Non ci sono statistiche di utilizzo, pubblicità "
        "o profilazione.",
    "Who receives it": "Chi li riceve",
    "Reading progress goes to the Audiobookshelf and Komga servers of this installation.":
        "I progressi di lettura vanno ai server Audiobookshelf e Komga di questa installazione.",
    "Your Kobo also keeps talking to the Kobo store (Rakuten Kobo), as it would without this service: its requests, "
    "with your Kobo account, pass through this server. What Kobo does with them is in its own privacy policy.":
        "Il tuo Kobo continua anche a parlare con lo store Kobo (Rakuten Kobo), come farebbe senza questo servizio: le "
        "sue richieste, con il tuo account Kobo, passano da questo server. Cosa ne fa Kobo è scritto nella sua "
        "informativa.",
    "Cookies": "Cookie",
    "There is one technical cookie, “abskobo”. It keeps you signed in for up to 30 days and protects the forms. It is "
    "strictly necessary and does not track you, so no consent is asked. Nothing is loaded from other sites.":
        "C'è un solo cookie tecnico, «abskobo». Ti mantiene collegato fino a 30 giorni e protegge i moduli. È "
        "strettamente necessario e non ti traccia, quindi non serve il consenso. Niente viene caricato da altri siti.",
    "How long, and how to delete it": "Per quanto tempo, e come eliminarli",
    "Data stays until you delete it. “Unpair” deletes what is known about one Kobo. “Delete my data”, on the "
    "main page, deletes everything stored here about you. Logs and backups are kept for as long as whoever runs "
    "this server decides.":
        "I dati restano finché non li elimini. «Scollega» elimina ciò che riguarda un Kobo. «Elimina i miei dati», "
        "nella pagina principale, elimina tutto ciò che è salvato qui su di te. Log e backup restano per il tempo "
        "deciso da chi gestisce il server.",
    "You can ask whoever runs this server to see, correct or delete your data. In the European Union you can also "
    "complain to your data protection authority.":
        "Puoi chiedere a chi gestisce il server di vedere, correggere o eliminare i tuoi dati. Nell'Unione Europea puoi "
        "anche rivolgerti all'autorità per la protezione dei dati (in Italia il Garante).",
    "Back": "Indietro",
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
