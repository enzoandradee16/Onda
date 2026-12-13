"""User-authorized, read-only playlist access via OAuth PKCE and loopback."""

import base64
import hashlib
import html
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
import re
import secrets
import time
import threading
from urllib.parse import parse_qs, urlencode, urlsplit
import webbrowser

import requests

from credentials import CredentialStore, CredentialError
from metadata import MetadataError
from playlist_options import DEFAULT_PLAYLIST_LIMIT, playlist_limit

REDIRECT_URI = "http://127.0.0.1:8765/callback"
SCOPES = "playlist-read-private playlist-read-collaborative"


class SpotifyPlaylistAccessDenied(MetadataError):
    """The authenticated API refused to read this playlist."""


def token_request(data):
    try:
        with requests.post(
            "https://accounts.spotify.com/api/token",
            data=data,
            timeout=(10, 25),
            allow_redirects=False,
        ) as response:
            if response.status_code != 200:
                raise MetadataError(
                    "O Spotify recusou a conexão. Confira o Client ID, o endereço de retorno e autorize novamente."
                )
            result = response.json()
        if (
            not isinstance(result, dict)
            or not isinstance(result.get("access_token"), str)
            or not result["access_token"]
        ):
            raise ValueError()
        return result
    except (requests.RequestException, ValueError) as exc:
        if isinstance(exc, MetadataError):
            raise
        raise MetadataError(
            "Não foi possível obter a autorização Spotify. Tente novamente."
        ) from None


def callback_page(
    valid, granted, return_url=None, *, translate=lambda text: text, language="pt-BR"
):
    """Static page: never reflect OAuth codes, state or errors into HTML."""
    if return_url not in (None, "onda://spotify-return"):
        raise ValueError("Endereço de retorno não permitido.")
    message = (
        "Autorização recebida. Volte para o ONDA."
        if granted
        else (
            "Autorização não concedida. Volte para o ONDA."
            if valid
            else "Retorno inválido. Volte para o ONDA e tente novamente."
        )
    )
    action = (
        (
            '<a href="onda://spotify-return">'
            + html.escape(translate('Voltar para o ONDA'))
            + '</a>'
            if return_url
            else '<button onclick="window.close()">'
            + html.escape(translate('Fechar esta aba'))
            + '</button>'
        )
        if valid
        else ""
    )
    script = "history.replaceState(null, '', location.pathname);"
    if valid:
        script += """
let seconds = 3;
const message = document.getElementById('status');
const tick = setInterval(() => {
  seconds -= 1;
  message.textContent = seconds > 0 ? RETURN_COUNTDOWN.replace('{seconds}', String(seconds)) : RETURN_FINISH;
  if (seconds <= 0) clearInterval(tick);
}, 1000);
setTimeout(() => {
  RETURN_ACTION
  window.close();
  setTimeout(() => { message.textContent = RETURN_HINT; }, 500);
}, 3000);
""".replace(
            "RETURN_ACTION",
            "location.href = " + json.dumps(return_url) + ";" if return_url else "",
        )
    script = (
        script.replace(
            "RETURN_COUNTDOWN", json.dumps(translate("Voltando em {seconds} segundos…"))
        )
        .replace("RETURN_FINISH", json.dumps(translate("Voltando para o ONDA…")))
        .replace(
            "RETURN_HINT",
            json.dumps(
                translate(
                    "Se a aba continuar aberta, você pode fechá-la e voltar para o ONDA."
                )
            ),
        )
    )
    return (
        "<!doctype html><html lang='"
        + (language if language in ("es", "en") else "pt-BR")
        + "'><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>ONDA · Spotify</title><style>"
        "body{font:17px system-ui;background:#101419;color:#eef3fa;display:grid;"
        "place-content:center;min-height:90vh;margin:24px;text-align:center}"
        "h1{color:#64ddc0}a,button{display:inline-block;background:#64ddc0;color:#101419;"
        "border:0;border-radius:10px;padding:12px 20px;text-decoration:none;font:inherit}"
        "</style><h1>ONDA</h1><p>" + html.escape(translate(message)) + "</p>"
        "<p id='status'>"
        + html.escape(
            translate(
                "Voltando em 3 segundos…"
                if valid
                else "Feche esta aba e tente conectar novamente."
            )
        )
        + "</p>"
        + action
        + "<script>"
        + script
        + "</script></html>"
    ).encode("utf-8")


def authorize(
    client_id,
    cancel,
    *,
    opener=webbrowser.open,
    port=8765,
    timeout=180,
    return_url=None,
    translate=lambda text: text,
    language="pt-BR",
):
    client_id = client_id.strip()
    if not re.fullmatch(r"[A-Fa-f0-9]{32}", client_id):
        raise MetadataError(
            "Cole o Client ID de 32 caracteres do aplicativo no Spotify Developers."
        )
    verifier, state = secrets.token_urlsafe(64), secrets.token_urlsafe(32)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .decode("ascii")
        .rstrip("=")
    )
    result = {}

    class Callback(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass  # Callback query contains a one-time code; never log it.

        def do_GET(self):
            parsed = urlsplit(self.path)
            query = parse_qs(parsed.query)
            valid = parsed.path == "/callback" and secrets.compare_digest(
                query.get("state", [""])[0], state
            )
            if valid:
                result.update(
                    code=query.get("code", [None])[0],
                    error=query.get("error", [None])[0],
                )
            body = callback_page(
                valid,
                valid and bool(result.get("code")) and not result.get("error"),
                return_url,
                translate=translate,
                language=language,
            )
            self.send_response(200 if valid else 400)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
            )
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except OSError:
                pass

    class LocalServer(HTTPServer):
        def get_request(self):
            connection, address = super().get_request()
            connection.settimeout(1)
            return connection, address

    try:
        server = LocalServer(("127.0.0.1", port), Callback)
    except OSError:
        raise MetadataError(
            "A porta local 8765 está ocupada. Feche outra conexão Spotify do Onda e tente novamente."
        ) from None
    with server:
        server.timeout = 0.25
        redirect = f"http://127.0.0.1:{server.server_port}/callback"
        url = "https://accounts.spotify.com/authorize?" + urlencode(
            {
                "client_id": client_id,
                "response_type": "code",
                "redirect_uri": redirect,
                "scope": SCOPES,
                "state": state,
                "code_challenge_method": "S256",
                "code_challenge": challenge,
            }
        )
        if not opener(url):
            raise MetadataError(
                "Não foi possível abrir o navegador padrão. Confira o navegador e tente novamente."
            )
        deadline = time.monotonic() + timeout
        while not result and not cancel.is_set() and time.monotonic() < deadline:
            server.handle_request()
    if cancel.is_set():
        raise MetadataError("Conexão Spotify cancelada.")
    if not result:
        raise MetadataError(
            "O tempo de autorização expirou. Clique em Conectar novamente."
        )
    if result.get("error") or not result.get("code"):
        raise MetadataError("A autorização Spotify não foi concedida.")
    tokens = token_request(
        {
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": result["code"],
            "redirect_uri": redirect,
            "code_verifier": verifier,
        }
    )
    if cancel.is_set():
        raise MetadataError("Conexão Spotify cancelada.")
    return client_id, tokens


class SpotifyAccount:
    def __init__(self, path):
        self.store = CredentialStore(path)
        self._token_lock = threading.RLock()
        self.client_id = self.refresh_token = self.access_token = ""
        self.expires_at = 0
        self.remember = False
        self.warning = ""
        try:
            saved = self.store.load()
            if saved:
                self.client_id, self.refresh_token = saved
                self.remember = True
        except (CredentialError, OSError):
            self.warning = "Não foi possível ler a conexão salva. Conecte novamente."

    @property
    def connected(self):
        return bool(self.client_id and (self.refresh_token or self.access_token))

    def accept(self, client_id, tokens, remember=False):
        with self._token_lock:
            return self._accept(client_id, tokens, remember)

    def _accept(self, client_id, tokens, remember=False):
        if not tokens.get("refresh_token"):
            raise MetadataError(
                "O Spotify não retornou uma conexão renovável. Autorize novamente."
            )
        if remember:
            self.store.save(client_id, tokens["refresh_token"])
        else:
            self.store.forget()
        self.client_id, self.refresh_token = client_id, tokens["refresh_token"]
        self.access_token = tokens["access_token"]
        self.expires_at = time.monotonic() + float(tokens.get("expires_in", 3600)) - 30
        self.remember = remember
        self.warning = ""

    def disconnect(self):
        with self._token_lock:
            return self._disconnect()

    def _disconnect(self):
        self.store.forget()
        self.client_id = self.refresh_token = self.access_token = ""
        self.expires_at = 0
        self.remember = False

    def token(self, force=False):
        with self._token_lock:
            return self._token(force)

    def _token(self, force=False):
        if not self.connected:
            raise MetadataError("Conecte sua conta Spotify primeiro.")
        if force or time.monotonic() >= self.expires_at:
            tokens = token_request(
                {
                    "grant_type": "refresh_token",
                    "client_id": self.client_id,
                    "refresh_token": self.refresh_token,
                }
            )
            refresh = tokens.get("refresh_token") or self.refresh_token
            if self.remember and refresh != self.refresh_token:
                self.store.save(self.client_id, refresh)
            self.refresh_token = refresh
            self.access_token = tokens["access_token"]
            self.expires_at = (
                time.monotonic() + float(tokens.get("expires_in", 3600)) - 30
            )
        return self.access_token

    def get(self, path, params=None):
        searching = path == "search"
        listing = path == "me/playlists"
        for attempt in range(2):
            token = self.token(force=bool(attempt))
            try:
                with requests.get(
                    "https://api.spotify.com/v1/" + path,
                    params=params,
                    headers={"Authorization": "Bearer " + token},
                    timeout=(10, 25),
                    allow_redirects=False,
                ) as response:
                    if response.status_code == 401 and not attempt:
                        continue
                    if response.status_code == 403:
                        if listing:
                            raise MetadataError(
                                'Não foi possível listar as playlists do Spotify. Reconecte sua conta e autorize o acesso às playlists.'
                            )
                        if searching:
                            raise MetadataError(
                                'Spotify negou acesso à pesquisa. Confira o aplicativo no Spotify Developers e o usuário autorizado, ou reconecte sua conta.'
                            )
                        if path.startswith("playlists/"):
                            raise SpotifyPlaylistAccessDenied(
                                "Spotify negou acesso: a playlist deve ser sua ou colaborativa. Confira também o usuário autorizado no Spotify Developers e o Premium do dono do app em modo de desenvolvimento. Você ainda pode importar um CSV."
                            )
                        raise MetadataError("O Spotify negou acesso ao catálogo.")
                    if response.status_code == 429:
                        delay = response.headers.get("Retry-After", "alguns")
                        delay = delay if str(delay).isdigit() else "alguns"
                        raise MetadataError(
                            f"Limite temporário do Spotify. Aguarde {delay} segundos e tente novamente."
                        )
                    if response.status_code != 200:
                        raise MetadataError(
                            'Não foi possível pesquisar no Spotify. Reconecte sua conta e tente novamente.'
                            if searching
                            else "Não foi possível ler a playlist Spotify. Confira o link e reconecte sua conta."
                        )
                    data = response.json()
                    if not isinstance(data, dict):
                        raise ValueError()
                    return data
            except requests.RequestException:
                raise MetadataError(
                    "Falha de conexão com o Spotify. Tente novamente."
                ) from None

    def playlists(self, offset=0, limit=50, cancelled=lambda: False):
        """One page of account playlists, without eagerly loading their tracks."""
        if (
            type(offset) is not int
            or not 0 <= offset <= 100000
            or type(limit) is not int
            or not 1 <= limit <= 50
        ):
            raise MetadataError('Página de playlists Spotify inválida.')
        if cancelled():
            raise MetadataError('Carregamento cancelado.')
        data = self.get('me/playlists', {'offset': offset, 'limit': limit})
        if cancelled():
            raise MetadataError('Carregamento cancelado.')
        page = data.get('items') or []
        if not isinstance(page, list):
            raise MetadataError('Não foi possível listar as playlists do Spotify.')
        rows, seen = [], set()
        for row in page:
            if not isinstance(row, dict):
                continue
            identity = row.get('id', '')
            if (
                not isinstance(identity, str)
                or not re.fullmatch(r'[A-Za-z0-9]{22}', identity)
                or identity in seen
            ):
                continue
            seen.add(identity)
            owner = row.get('owner') if isinstance(row.get('owner'), dict) else {}
            details = row.get('items') or row.get('tracks') or {}
            total = details.get('total') if isinstance(details, dict) else None
            images = row.get('images') if isinstance(row.get('images'), list) else []
            rows.append(
                dict(
                    id=identity,
                    title=row.get('name') or 'Playlist Spotify',
                    owner=owner.get('display_name') or owner.get('id') or '',
                    count=total if type(total) is int and total >= 0 else None,
                    source_url='https://open.spotify.com/playlist/' + identity,
                    cover_url=next(
                        (
                            item['url']
                            for item in images
                            if isinstance(item, dict)
                            and isinstance(item.get('url'), str)
                            and item['url'].startswith('https://')
                        ),
                        '',
                    ),
                    collaborative=bool(row.get('collaborative')),
                )
            )
        next_offset = offset + len(page)
        return dict(
            playlists=rows,
            next_offset=(
                next_offset
                if page and data.get('next') and next_offset <= 100000
                else -1
            ),
        )

    def playlist(
        self, playlist_id, limit=DEFAULT_PLAYLIST_LIMIT, cancelled=lambda: False
    ):
        limit = playlist_limit(limit)
        if not re.fullmatch(r"[A-Za-z0-9]{22}", playlist_id):
            raise MetadataError("ID de playlist Spotify inválido.")
        meta = self.get("playlists/" + playlist_id)
        records, offset, skipped, total = [], 0, 0, None
        while offset < limit:
            if cancelled():
                raise MetadataError("Carregamento cancelado.")
            data = self.get(
                f"playlists/{playlist_id}/items",
                {"offset": offset, "limit": min(50, limit - offset)},
            )
            page = data.get("items") or []
            total = data.get("total", total)
            for row in page:
                track = (
                    (row.get("item") or row.get("track") or {})
                    if isinstance(row, dict)
                    else {}
                )
                if (
                    not isinstance(track, dict)
                    or track.get("type") != "track"
                    or track.get("is_local")
                    or (isinstance(row, dict) and row.get("is_local"))
                    or not re.fullmatch(r"[A-Za-z0-9]{22}", str(track.get("id", "")))
                ):
                    skipped += 1
                    continue
                from metadata import spotify_record

                records.append(
                    spotify_record(
                        track,
                        track['id'],
                        "https://open.spotify.com/track/" + track['id'],
                    )
                )
            offset += len(page)
            if not page or not data.get("next"):
                break
        note = f"Spotify conectado: {len(records)} músicas; {skipped} itens locais/indisponíveis/episódios ignorados."
        if isinstance(total, int) and offset < total:
            note += f" Limite de {limit} atingido (playlist: {total} itens). Aumente em Configurações para carregar mais."
        return {
            "title": meta.get("name") or "Playlist Spotify",
            "tracks": records,
            "note": note,
            "_total": total,
            "_skipped": skipped,
            "_capped": isinstance(total, int) and offset < total,
            "cover_url": next(
                (
                    image.get("url")
                    for image in meta.get("images", [])
                    if image.get("url")
                ),
                None,
            ),
            "subtitle": (meta.get("owner") or {}).get("display_name") or "Spotify",
            "kind": "playlist",
        }
