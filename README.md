<img src="abskobo/static/logo.svg" alt="" width="96" height="96">

# abs-kobo-sync

Read your [Audiobookshelf](https://www.audiobookshelf.org/) (ABS) ebooks on a Kobo, using the reader's own Sync button.
No Calibre, no second copy of your books to look after. If you also use [Komga](https://komga.org/), its books and comics
can arrive on the same Kobo, through the same sync.

- **Books**: EPUBs are delivered as KEPUB, with cover, authors and series.
- **You choose what goes where**: pick one or more ABS collections for each Kobo, or the whole library. Collections
  show up as shelves.
- **Komga, if you want it**: EPUB, CBZ and CBR, in separate or mixed libraries. Comics open as fixed-layout books.
- **Two-way progress**: position and "finished" status travel from Kobo to ABS or Komga and back. The most recent reading wins.
- **Kobo store**: your purchases and your Kobo account keep working.
- **Several readers, several users**: every Kobo has its own address, tied to one ABS user.
- **English and Italian**: the web page follows the language of your browser.

## How it works

```
Kobo  <──sync──>  abs-kobo  <──API──>  Audiobookshelf
                      │
                      ├──────<──API──>  Komga (optional)
                      └──────────────>  Kobo store (optional)
```

The Kobo is told to use abs-kobo instead of the Kobo store. abs-kobo answers with your ABS books and adds whatever the
store returns. It converts books with [kepubify](https://github.com/pgaskin/kepubify), and translates the reading position
between the Kobo's format and the one used by the ABS web reader.
The only thing it writes to ABS and Komga is the reading progress.

## Requirements

- **Audiobookshelf 2.26 or newer** (API keys are needed), with ebooks in EPUB format and without DRM. Tested with 3.0.1.
- **Docker** with Compose, on an amd64 or arm64 machine that can reach ABS.
- **A Kobo** already set up with a Kobo account, and a USB cable to change one line in a file. Tested on a Kobo Aura
  with firmware 4.38.
- **An address the Kobo can reach.** To sync away from home you need a domain and a reverse proxy with HTTPS.

## Installation

### 1. Start the container

```sh
mkdir abs-kobo && cd abs-kobo
curl -fO https://raw.githubusercontent.com/Prangel85/abs-kobo-sync/main/compose.yaml
curl -f -o .env https://raw.githubusercontent.com/Prangel85/abs-kobo-sync/main/.env.example
```

Edit `.env`:

| Variable | |
|---|---|
| `ABS_URL` | Address of Audiobookshelf as seen from the container, e.g. `http://192.168.1.10:13378`. Not `localhost`: inside the container that is the container itself |
| `PUBLIC_URL` | Address the Kobo will use, e.g. `https://kobo.example.com` |

Then:

```sh
docker compose up -d
docker compose logs -f
```

### 2. Make it reachable

Point your reverse proxy at port `8484`, using the host name you chose for `PUBLIC_URL`. If the proxy runs in Docker, put
both containers on the same network and remove `ports` from `compose.yaml`. Keep your own changes in a
`compose.override.yaml`, which Compose merges automatically and Git ignores.

- **Nginx**: sync headers can be larger than its default buffers. Add `proxy_buffer_size 128k;`, `proxy_buffers 4 256k;`
  and `proxy_busy_buffers_size 256k;`.
- **Cloudflare and similar services**: the Kobo cannot get past browser checks or sign-in pages. For `/kobo/*` turn off
  challenges (Bot Fight Mode, Under Attack, Managed Challenge) and access policies, and keep the minimum TLS version at 1.2.
- **Authentication proxies**: see [below](#authentication-proxy).

### 3. Prepare Audiobookshelf

1. Create a collection, for instance "Kobo", and add a few books to it.
2. As an administrator, create an API key in the settings, assigned to the user whose books and progress you want to sync.

### 4. Pair the Kobo

1. Open `PUBLIC_URL` in a browser and sign in with the API key.
2. Under *Add a Kobo* give it a name, choose the collections and press *Add*.
3. Copy the `api_endpoint=…` line shown on the page.
4. Connect the Kobo over USB and open `.kobo/Kobo/Kobo eReader.conf`, in a hidden folder. **Make a copy of it first.**
5. Under `[OneStoreServices]` replace the `api_endpoint` line with the one you copied. There must be only one.
6. Eject the Kobo and tap Sync.

To undo it, set the line back to `api_endpoint=https://storeapi.kobo.com`.

> The address contains the reader's key: anyone who has it can download that reader's books. If you lose the Kobo, press
> *Unpair this Kobo* on the web page.

## Everyday use

- **Add a book**: put it in the collection in ABS, then sync.
- **Remove a book**: take it out of the collection. It disappears from the Kobo at the next sync. If a chosen collection
  is deleted, or ABS cannot reach its files, nothing is removed.
- **Books deleted on the Kobo** stay in ABS and do not come back until you press *Send the books removed on the
  Kobo again*.
- **Shelves that come from ABS** are managed in ABS: changes made to them on the Kobo are undone.
- **Items with both audiobook and ebook**: only the ebook part is synced, and "finished" does not affect the audiobook.
- **If ABS is down**, progress sent by the Kobo is kept and delivered at a later sync.
- **Usage statistics** from the reader are not forwarded to Kobo.

Limits: from ABS, EPUB only (no PDF, MOBI, CBZ or audiobooks). Highlights and notes stay on the Kobo.

## Komga

Audiobookshelf is still needed: it is how you sign in to the web page. To add Komga:

1. Set `KOMGA_URL` in `.env` to the address of Komga as seen from the container, e.g. `http://192.168.1.10:25600`, and
   run `docker compose up -d`. If your `compose.yaml` is older than version 0.4.0, add the `KOMGA_URL` line to it first.
2. In Komga, create an API key in your account settings. The user must be allowed to download files and read pages.
3. Paste the key in the *Komga* section of the abs-kobo web page.
4. Press *Change what to sync* on each Kobo and choose read lists, collections or whole libraries.

Good to know:

- **Comics** (CBZ, CBR) are turned into fixed-layout EPUBs, one page per chapter, so progress is exact to the page. Large
  pages are scaled down to what a 7" Kobo can show. The first download of a volume can take several seconds.
- **Space**: a volume can still take tens of megabytes. A read list or a collection is usually better than a whole library.
- **Manga**: set the reading direction of the series to "right to left" in Komga, otherwise it opens left to right.
- **If Komga is down**, or a chosen list is deleted, nothing is removed from the Kobo and ABS books keep syncing.

Tested with a CBZ library on a Kobo Aura with firmware 4.38. CBR, EPUB and mixed libraries are covered by the automated
tests against Komga 1.30.3.

## Configuration

Set these in `.env`:

| Variable | Default | |
|---|---|---|
| `ABS_URL` | required | Address of Audiobookshelf as seen from the container |
| `PUBLIC_URL` | required | Address the Kobo uses |
| `KOMGA_URL` | off | Address of Komga as seen from the container, see [above](#komga) |
| `ABS_KOBO_VERSION` | `latest` | Image version |
| `KOBO_STORE_PROXY` | `true` | `false` leaves the Kobo store out completely |
| `CACHE_MAX_MB` | `4096` | Space for converted books; the least used are deleted first |
| `LOG_LEVEL` | `INFO` | `DEBUG` also shows covers and store redirects |
| `AUTH_PROXY_HEADER` | off | See below |
| `AUTH_PROXY_TRUSTED_IPS` | any | See below |
| `PRIVACY_CONTACT` | none | Who to contact about personal data, shown on the privacy page |
| `TZ` | `UTC` | Time zone of the log |

### Authentication proxy

The web page can sit behind authentik, Authelia or similar. **Leave `/kobo/` out of the authentication**: the reader cannot
sign in, and there access is protected by the key in the address.

By default the page still asks for the ABS API key. To sign in directly as the proxy's user:

| Variable | |
|---|---|
| `AUTH_PROXY_HEADER` | Header carrying the user name, e.g. `X-authentik-username` or `Remote-User` |
| `AUTH_PROXY_TRUSTED_IPS` | Optional. Addresses or networks it is accepted from, separated by commas, e.g. `172.18.0.5` |

The API key is then needed only once, to link the proxy's user to the ABS one. *Switch user* removes the link.

> Whoever can set that header can sign in as anyone. Turn this on only if the page can be reached solely through the proxy
> (so remove `ports` from `compose.yaml`) **and** the proxy always sets or strips the header. With Traefik's forward auth
> it must be listed in `authResponseHeaders`, otherwise the one sent by the browser would go through.

## Updates and backups

```sh
docker compose pull && docker compose up -d
```

Every release stays available as `ghcr.io/prangel85/abs-kobo-sync:<version>`. To go back to an earlier one, or to stay on
one, set `ABS_KOBO_VERSION` in `.env`.

The `data` volume holds the ABS and Komga API keys and the record of what is on each reader: include it in your backups, and keep
them private.

## Privacy and accessibility

- abs-kobo-sync sends nothing to its authors: no telemetry, no update checks, no third-party content.
- The web page uses one technical cookie to keep you signed in, so there is no consent banner. What is stored, and how to
  delete it, is explained at `/privacy`. *Delete my data* on the main page removes everything about a user.
- **If you let other people use your installation**, you decide what happens to their data. Set `PRIVACY_CONTACT`, and
  check whether data protection rules such as the GDPR apply to you: purely personal or household use is usually
  outside them, offering the service to the public or at work is not.
- The web page is built to meet WCAG 2.1 level AA and is checked with automated tools, which cannot find everything.
  Please report any barrier you meet.
- Only use it with books you have the right to use. It does not remove DRM.

## Security

Keep the container behind HTTPS and update it regularly. To report a vulnerability, see [SECURITY.md](SECURITY.md).

## Troubleshooting

Run `docker compose logs -f` and tap Sync. The log never contains reader keys, but it does contain book titles.

| What you see | What it means |
|---|---|
| Nothing new | The Kobo does not reach the container: check the `api_endpoint` line, then DNS and reverse proxy |
| `-> 401` on every request | Wrong key in `api_endpoint`, or the reader was unpaired. A single `401` is normal |
| `sync without the ABS books` | ABS cannot be reached, or the API key is no longer valid |
| `sync without the Komga books` | Komga cannot be reached, or the API key is no longer valid. ABS books are not affected |
| `the Kobo store answered …` | The Kobo store refused the request. ABS books are not affected |
| Sync stopped after a firmware update | Updates can remove the `api_endpoint` line: check that it is still there |
| Sync stuck at "Checking for updates" on firmware 6 | Turn on *Compatibility with firmware 6 and newer*, see [below](#firmware-6-and-newer) |

### Firmware 6 and newer

Firmware 6 is [reported](https://github.com/janeczku/calibre-web/issues/3776) to stop syncing when a server redirects it to
the Kobo store. On the web page, under *Kobo settings*, each Kobo has an option that makes abs-kobo fetch the store's
answers itself. It is off by default, because firmware 4 does not need it.

This option follows a fix that other projects report working on firmware 6, but it has not been tried here on a real
device yet. If you use it, please [open an issue](https://github.com/Prangel85/abs-kobo-sync/issues) to say how it went.

## Development

```sh
docker build -t abs-kobo .
pip install -e ".[dev]"     # kepubify must be in the PATH, or set KEPUBIFY=/path/to/kepubify
pytest
```

`tests/test_e2e.py` only runs with `ABS_TEST_URL` and `ABS_TEST_BOOKS` set. **Use an empty, disposable ABS: it deletes the
libraries it finds.** `tests/test_komga.py` also needs `KOMGA_TEST_URL` and `KOMGA_TEST_KEY`, the key printed by
`tests/start_komga.sh`. The [workflow](.github/workflows/docker.yml) shows how to start one.

To add a language to the web page, add its dictionary to `abskobo/i18n.py`.

## How this project was made

I did not write this code myself. The code, the tests and this documentation were written by
[Claude](https://claude.com/claude-code), Anthropic's AI assistant. I had the idea, decided what the app should do, and
tried it on my own Kobo and server, where I use it.

There is an automated test suite that runs against a real Audiobookshelf and a real Komga, but the code has not had an independent review
by a developer. Keep that in mind before exposing it to the internet. Bug reports, reviews and corrections are welcome.

## Credits and license

Based on [kobobridge](https://github.com/Rezarys/kobobridge) by Younes Z. (MIT). Conversion by
[kepubify](https://github.com/pgaskin/kepubify) (MIT). Released under the [MIT license](LICENSE);
software included in the image is listed in [THIRD_PARTY_LICENSES.txt](THIRD_PARTY_LICENSES.txt).
Not affiliated with Audiobookshelf, Komga or Rakuten Kobo. Their names belong to their owners and are used only to say
what this software works with.
