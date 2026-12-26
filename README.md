# abs-kobo

Gli ebook di [Audiobookshelf](https://www.audiobookshelf.org/) (ABS) sul Kobo, con il sync normale del lettore.
ABS resta l'unica libreria: niente Calibre, niente copie da gestire.

- **Libri**: gli EPUB arrivano convertiti in KEPUB, con copertina, autori e serie.
- **Scelta**: una o più collezioni di ABS decidono cosa va su ciascun Kobo. Le collezioni diventano scaffali.
- **Progresso nei due sensi**: posizione e stato «finito» passano da Kobo ad ABS e viceversa. Vince la lettura più recente.
- **Store Kobo**: acquisti e account ufficiali continuano a funzionare.
- **Più lettori e più utenti**: ogni Kobo ha un indirizzo suo, legato a un utente di ABS.

## Installazione

1. `cp .env.example .env` e imposta indirizzo di ABS, nome host pubblico e rete Docker di Traefik.
   ABS deve essere raggiungibile da quella rete.
2. `docker compose up -d --build`
3. In Cloudflare crea il record DNS (o la voce del tunnel) per il nome host, come per gli altri servizi.
4. In ABS crea una collezione, per esempio «Kobo», e una chiave API per il tuo utente
   (Impostazioni → Chiavi API, da amministratore).
5. Apri l'indirizzo pubblico, entra con la chiave, aggiungi il Kobo e copia la riga `api_endpoint=…`.

### Sul Kobo

1. Collegalo via USB e apri `.kobo/Kobo/Kobo eReader.conf` (cartella nascosta). **Fanne una copia.**
2. Sotto `[OneStoreServices]` sostituisci la riga `api_endpoint` con quella copiata. Dev'essercene una sola.
3. Espelli il Kobo e tocca Sincronizza.

Per tornare indietro: `api_endpoint=https://storeapi.kobo.com`.

### Cloudflare

Il Kobo non sa superare controlli del browser né pagine di accesso. Per il percorso `/kobo/*`:

- niente Cloudflare Access: se vuoi usarlo, proteggi il resto e lascia `/kobo/*` in Bypass;
- niente sfide (Bot Fight Mode, «Under Attack», Managed Challenge): se servono altrove, crea una regola WAF di tipo Skip;
- versione TLS minima 1.2, non 1.3.

L'indirizzo del Kobo contiene la sua chiave: chi lo ha può scaricare i libri di quel lettore. Se il Kobo va perso, premi Scollega.

## Come si comporta

- Un libro tolto dalla collezione sparisce dal Kobo al sync successivo. Se una collezione scelta viene eliminata, o i
  file di ABS non sono raggiungibili, non viene tolto niente.
- Un libro rimosso dal Kobo resta in ABS e non torna, finché non premi «Rimanda i libri tolti».
- Gli scaffali che vengono da ABS si modificano in ABS: le modifiche fatte sul Kobo vengono annullate.
- Se un elemento di ABS ha sia audiolibro sia ebook, si sincronizza solo la parte ebook e «finito» non tocca l'audiolibro.
- Se ABS è spento, il progresso del Kobo viene conservato e inviato al sync successivo.
- Le statistiche d'uso del lettore non vengono inoltrate a Kobo.

Limiti: solo EPUB senza DRM (no PDF, MOBI, CBZ, audiolibri). Sottolineature e note restano sul Kobo.

## Impostazioni facoltative

| Variabile | Valore predefinito | |
|---|---|---|
| `KOBO_STORE_PROXY` | `true` | `false` esclude del tutto lo store Kobo |
| `CACHE_MAX_MB` | `4096` | Spazio per i libri convertiti; i meno usati vengono eliminati |
| `LOG_LEVEL` | `INFO` | `DEBUG` mostra anche copertine e rimandi allo store |

### Proxy di autenticazione

La pagina web può stare dietro authentik, Authelia o simili. **`/kobo/` va escluso dall'autenticazione**: il lettore non
sa fare il login, e lì l'accesso è protetto dalla chiave contenuta nell'indirizzo.

Di base la pagina chiede comunque la chiave API di ABS. Per entrare direttamente con l'utente del proxy:

| Variabile | |
|---|---|
| `AUTH_PROXY_HEADER` | Intestazione con il nome utente, p.es. `X-authentik-username` o `Remote-User`. Vuota: spento |
| `AUTH_PROXY_TRUSTED_IPS` | Facoltativa. Indirizzi o reti da cui accettarla, separati da virgole, p.es. `172.18.0.5` |

La chiave API serve solo al primo accesso, per abbinare l'utente del proxy a quello di ABS. «Cambia utente» toglie l'abbinamento.

> Chi può scrivere quell'intestazione può entrare come chiunque. Accendi l'opzione solo se la pagina si raggiunge
> unicamente dal proxy **e** il proxy imposta o rimuove sempre l'intestazione. Con il forward auth di Traefik deve
> comparire in `authResponseHeaders`, altrimenti passerebbe quella inviata dal browser.

Nel volume `data` ci sono le chiavi API di ABS e l'elenco di cosa è su ciascun lettore: includilo nei backup.

## Test

    pip install -e ".[dev]"        # serve anche kepubify nel PATH, oppure KEPUBIFY=/percorso
    pytest

`tests/test_e2e.py` parte solo con `ABS_TEST_URL` e `ABS_TEST_BOOKS`. **Usa un ABS vuoto e usa e getta: elimina le librerie che trova.**

## Origine

Parte da [kobobridge](https://github.com/Rezarys/kobobridge) di Younes Z. (MIT). La conversione è di
[kepubify](https://github.com/pgaskin/kepubify) (MIT). Progetto indipendente da Audiobookshelf e da Rakuten Kobo.
