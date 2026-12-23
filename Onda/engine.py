"""Download engine: isolated worker, structured events, no UI dependencies."""

from __future__ import annotations

import json
import hashlib
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
from urllib.parse import urlsplit

MODES = {
    "Vídeo · melhor qualidade (MKV)": "video",
    "Vídeo · MP4": "mp4",
    "Áudio · original, sem recodificar": "original",
    "Áudio · MP3 (320 kbps)": "mp3",
    "Áudio · M4A (AAC)": "m4a",
    "Áudio · FLAC": "flac",
    "Fotos · todas do carrossel": "photos",
    "Publicação · fotos e vídeos originais": "social",
}
HEIGHTS = {
    "Melhor disponível": None,
    "2160p / 4K": 2160,
    "1440p": 1440,
    "1080p": 1080,
    "720p": 720,
    "480p": 480,
}
MP3_QUALITIES = ("320 kbps", "256 kbps", "192 kbps", "128 kbps", "96 kbps")
M4A_QUALITIES = ("256 kbps", "192 kbps", "128 kbps", "96 kbps")
FPS_OPTIONS = {
    "Original": None,
    "24 fps": 24,
    "30 fps": 30,
    "60 fps": 60,
    "120 fps": 120,
}


def audio_bitrate(config):
    mode = config["mode"]
    choices = MP3_QUALITIES if mode == "mp3" else M4A_QUALITIES
    quality = config.get("audio_quality") or choices[0]
    if quality not in choices:
        raise ValueError("Qualidade de áudio inválida para o formato escolhido.")
    return quality.split()[0]


def validate_url(value: str) -> str:
    from media_links import unwrap_google

    value = unwrap_google(value.strip())
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").lower().rstrip(".")
        if (
            parsed.scheme not in ("http", "https")
            or not host
            or any(c.isspace() for c in value)
        ):
            raise ValueError("Informe um link HTTP ou HTTPS completo.")
        if parsed.username or parsed.password:
            raise ValueError("Não coloque senhas no link.")
        _ = parsed.port
    except ValueError as exc:
        raise ValueError(f"Link inválido: {exc}") from exc
    for domain in (
        "spotify.com",
        "spotify.link",
        "music.apple.com",
        "itunes.apple.com",
    ):
        if host == domain or host.endswith("." + domain):
            raise ValueError(
                "Spotify e Apple Music: use o aplicativo oficial para ouvir offline. "
                "O Onda não exporta o catálogo protegido desses serviços."
            )
    return value


def binaries(folder: str = "") -> bool:
    if folder:
        suffix = ".exe" if os.name == "nt" else ""
        return all(
            (Path(folder) / (name + suffix)).is_file() for name in ("ffmpeg", "ffprobe")
        )
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def build_options(config: dict) -> dict:
    from playlist_options import playlist_limit

    max_items = playlist_limit(config.get("playlist_limit", 1000))
    mode = config["mode"]
    if mode not in MODES.values():
        raise ValueError("Formato inválido.")
    height = config.get("height")
    if height not in HEIGHTS.values():
        raise ValueError("Resolução inválida.")
    options = {
        "paths": {"home": str(Path(config["folder"]).resolve())},
        "outtmpl": {
            "default": "%(artist,uploader|Artista desconhecido).80B - %(track,title).140B.%(ext)s"
        },
        "windowsfilenames": True,
        "noplaylist": not config.get("playlist", False),
        "playlistend": max_items if config.get("playlist", False) else 1,
        "overwrites": False,
        "retries": 3,
        "fragment_retries": 3,
        "socket_timeout": 20,
        "ignoreerrors": False,
        "quiet": True,
        "no_warnings": False,
        "noprogress": True,
        "continuedl": config.get("resume_downloads", True),
        "concurrent_fragment_downloads": 2,
        "js_runtimes": {"deno": {}, "node": {}},
        "match_filter": reject_live,
    }
    from performance import thread_args

    conversion_args = thread_args(config)
    if conversion_args:
        options["postprocessor_args"] = {
            "ffmpeg_i": conversion_args,
            "ffmpeg_o": conversion_args,
        }
    if config.get("ffmpeg"):
        options["ffmpeg_location"] = config["ffmpeg"]
    if config.get("cookies_file"):
        from session_cookies import cookie_source

        options["cookiefile"] = cookie_source(config["cookies_file"])
    if mode in ("mp3", "m4a"):
        bitrate = audio_bitrate(config)
    if config.get("output_artist") and config.get("output_title"):
        from yt_dlp.utils import sanitize_filename

        name = sanitize_filename(
            config["output_artist"][:80] + " - " + config["output_title"][:140],
            restricted=False,
        )
        options["outtmpl"] = {"default": name.replace("%", "%%") + ".%(ext)s"}
    if mode == "social":
        options["outtmpl"] = {
            "default": "%(uploader|Publicação).60B - %(title).120B - %(playlist_index|1)s.%(ext)s"
        }
        options["format"] = "bestvideo+bestaudio/best"
        options["noplaylist"] = False
        options["playlistend"] = 100
        options["postprocessors"] = []
    elif mode == "photos":
        raise ValueError("Fotos devem ser baixadas pelo extrator de publicações.")
    elif mode in ("video", "mp4"):
        fps = config.get("fps")
        if fps not in FPS_OPTIONS.values():
            raise ValueError("FPS inválido.")
        fps_limit = f"[fps<=?{fps}]" if fps else ""
        # Prefer a native stream within the limits, using the shorter side for
        # vertical video. A single-quality source can be reduced after download.
        limits = [f"[height<=?{height}]", f"[width<=?{height}]"] if height else [""]
        branches = []
        for limit in limits:
            constraints = limit + fps_limit
            if mode == "mp4":
                branches += [
                    f"bestvideo[ext=mp4]{constraints}+bestaudio[ext=m4a]",
                    f"best[ext=mp4]{constraints}",
                ]
            branches += [
                f"bestvideo{constraints}+bestaudio",
                f"best{constraints}",
                f"bestvideo{constraints}",
            ]
        if height or fps:
            branches += ["bestvideo+bestaudio", "best", "bestvideo"]
            options["format_sort"] = ([f"res:{height}"] if height else []) + (
                [f"fps:{fps}"] if fps else []
            )
        options["format"] = "/".join(dict.fromkeys(branches))
        options["merge_output_format"] = "mp4/mkv" if mode == "mp4" else "mkv"
        options["postprocessors"] = [
            {
                "key": (
                    "FFmpegVideoConvertor" if mode == "mp4" else "FFmpegVideoRemuxer"
                ),
                "preferedformat": "mp4" if mode == "mp4" else "mkv",
            }
        ]
    else:
        options["format"] = "bestaudio" if mode == "original" else "bestaudio/best"
        if mode == "original":
            # Download an audio-only stream unchanged. Never allow best->MP3 fallback.
            options["postprocessors"] = []
            return options
        processor = {
            "key": "FFmpegExtractAudio",
            "preferredcodec": "best" if mode == "original" else mode,
        }
        if mode == "mp3":
            processor["preferredquality"] = bitrate
        # Honor bitrate even when source and target codecs already match.
        options["postprocessors"] = [] if mode in ("mp3", "m4a") else [processor]
    return options


def reject_live(info, *, incomplete=False):
    if info.get("is_live") or info.get("live_status") == "is_upcoming":
        return "Transmissões ao vivo e estreias futuras não são suportadas."


def download_with_recovery(url, options, configure, saved):
    """Bounded YouTube 403 recovery, with an extra delayed audio attempt."""
    from yt_dlp import YoutubeDL
    from yt_dlp.utils import DownloadError

    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    youtube = any(
        host == domain or host.endswith("." + domain)
        for domain in ("youtube.com", "youtu.be")
    )
    failed_audio_formats = set()
    from yt_dlp.postprocessor.common import PostProcessor

    class RememberAudioFormat(PostProcessor):
        def run(self, info):
            # before_dl runs after selection, even if the first media GET fails.
            if info.get('vcodec') == 'none' and info.get('format_id'):
                failed_audio_formats.add(str(info['format_id']))
            return [], info

    attempts = (
        3 if youtube and options.get('format') in ('bestaudio', 'bestaudio/best') else 2
    )
    for attempt in range(attempts):
        if attempt == 2:
            import random

            emit(
                'stage',
                message='HTTP 403 persistiu. Aguardando antes da última tentativa de áudio…',
            )
            time.sleep(1.0 + random.random())
        current = dict(options)
        if attempt:
            # The selector keeps the requested codec/resolution/FPS constraints.
            # Testing is lazy: reject inaccessible candidates before choosing one.
            current["check_formats"] = "selected"
            selector = options.get('format')
            if failed_audio_formats and selector in ('bestaudio', 'bestaudio/best'):
                # A short format probe can succeed while the full transfer is denied.
                # Prefer a different stream of this same video; preserve original-audio mode.
                filters = ''.join(
                    '[format_id!=' + value + ']'
                    for value in sorted(failed_audio_formats)
                    if all(c.isalnum() or c in '._-' for c in value)
                )
                if filters:
                    alternatives = '/'.join(
                        branch + filters for branch in selector.split('/')
                    )
                    current['format'] = (
                        'bestaudio[protocol^=m3u8]' + filters + '/' + alternatives
                    )
                    emit(
                        'log',
                        message='Recuperação HTTP 403: formatos recusados: '
                        + ', '.join(sorted(failed_audio_formats))
                        + '; priorizando áudio HLS do mesmo vídeo.',
                    )
        try:
            with YoutubeDL(current) as downloader:
                from kwai import OndaKwaiIE

                if OndaKwaiIE.suitable(url):
                    downloader.add_info_extractor(OndaKwaiIE(downloader))
                    configure(downloader)
                    info = downloader.extract_info(
                        url, download=False, process=False, ie_key=OndaKwaiIE.ie_key()
                    )
                    downloader.process_ie_result(info, download=True)
                    return 0
                configure(downloader)
                if youtube:
                    downloader.add_post_processor(
                        RememberAudioFormat(downloader), when="before_dl"
                    )
                return downloader.download([url])
        except DownloadError as exc:
            forbidden = "HTTP Error 403" in str(exc)
            if not (youtube and forbidden):
                raise
            if attempt == attempts - 1 or saved:
                raise RuntimeError(
                    "O YouTube recusou o acesso ao arquivo (HTTP 403). "
                    "Tente novamente mais tarde. Se persistir, atualize o yt-dlp. "
                    "Detalhes: " + str(exc)
                ) from exc
            emit(
                "stage",
                message="YouTube recusou o áudio/vídeo. Atualizando links e testando formatos…",
            )
            emit(
                "log",
                message="Recuperação HTTP 403: nova consulta ao mesmo vídeo; "
                "formatos indisponíveis serão descartados.",
            )


def emit(kind: str, **values):
    print(json.dumps({"type": kind, **values}, ensure_ascii=True), flush=True)


class Logger:
    def __init__(self, config=None):
        config = config or {}
        self.youtube_options = {}
        self.youtube_cookiejar = None
        if config.get('cookies_file'):
            self.youtube_options['cookiefile'] = config['cookies_file']

    def debug(self, message):
        if not message.startswith("[debug]"):
            emit("log", message=message)

    def warning(self, message):
        emit("log", message="Aviso: " + message)

    def error(self, message):
        emit("log", message="Erro: " + message)


def ask_version(record, candidates, input_stream=None):
    fields = (
        "id",
        "title",
        "channel",
        "uploader",
        "duration",
        "match_score",
        "source_url",
        "manual_review",
        "match_reasons",
        "match_confidence",
    )
    emit(
        "choose_version",
        title=record["title"],
        artists=record.get("artists", []),
        audio_provider=record.get("_audio_provider", "YouTube"),
        duration_ms=record.get("duration_ms"),
        candidates=[{k: c.get(k) for k in fields} for c in candidates],
    )
    try:
        reply = json.loads((input_stream or sys.stdin).readline())
        selected = reply.get("selected_id")
    except (ValueError, AttributeError):
        raise ValueError("A escolha da versão foi interrompida.") from None
    for candidate in candidates:
        if candidate["id"] == selected:
            return {
                **candidate,
                "selection": "user",
                "remember_choice": reply.get('remember_choice') is True,
            }
    raise ValueError("Nenhuma versão válida foi selecionada.")


def ask_catalog(anchor, candidates, input_stream=None):
    from catalog_match import picker_event

    event = picker_event(anchor, candidates)
    fields = (
        "id",
        "title",
        "artists",
        "platform",
        "album",
        "duration",
        "duration_ms",
        "match_score",
        "source_url",
        "match_reasons",
        "match_confidence",
    )
    emit(
        "choose_catalog",
        title=event["title"],
        artists=event["artists"],
        duration_ms=event["duration_ms"],
        candidates=[{k: row.get(k) for k in fields} for row in event["candidates"]],
    )
    try:
        selected_id = json.loads((input_stream or sys.stdin).readline()).get(
            "selected_id"
        )
    except (ValueError, AttributeError):
        raise ValueError("A escolha de metadados foi interrompida.") from None
    for row in candidates:
        if row["source_url"] == selected_id:
            return row
    raise ValueError("Nenhuma faixa válida do catálogo foi selecionada.")


def ask_review(record, input_stream=None, audio_source=None):
    from review import apply_review

    emit("review_metadata", record=record, audio_source=audio_source)
    try:
        changes = json.loads((input_stream or sys.stdin).readline())["changes"]
    except (ValueError, KeyError, TypeError):
        raise ValueError("A revisão foi interrompida.") from None
    return apply_review(record, changes)


def ask_duplicate(path, input_stream=None):
    emit("choose_duplicate", path=str(path), size=path.stat().st_size)
    try:
        choice = json.loads((input_stream or sys.stdin).readline())["choice"]
    except (ValueError, KeyError, TypeError):
        raise ValueError("A escolha do arquivo duplicado foi interrompida.") from None
    if choice not in ("keep", "replace", "skip"):
        raise ValueError("Escolha inválida para arquivo duplicado.")
    return choice


def ask_media(candidates, input_stream=None):
    emit("choose_media", candidates=candidates)
    try:
        value = json.loads((input_stream or sys.stdin).readline())
        from media_selection import validate_selection

        selected, modes = validate_selection(value, candidates)
    except (ValueError, KeyError, TypeError):
        raise ValueError("A seleção de fotos e vídeos foi interrompida.") from None
    return {"selected_ids": selected, "media_modes": modes} if modes else selected


def ask_flac_browser(record, url, input_stream=None):
    from flac_browser import INSTRUCTIONS

    emit("choose_flac", record=record, url=url, message=INSTRUCTIONS)
    try:
        reply = json.loads((input_stream or sys.stdin).readline())
        if reply.get("cancel") or not reply.get("path"):
            raise ValueError()
        return reply["path"]
    except (ValueError, TypeError, AttributeError):
        raise ValueError("Seleção do arquivo FLAC cancelada.") from None


def run_worker(config: dict) -> int:
    from download_defaults import effective_download

    try:
        config = effective_download(config)
        session_logger = Logger(config)
        from yt_dlp.postprocessor.common import PostProcessor

        from metadata import MetadataClient, is_streaming_link

        record = match = cover = None
        streaming = is_streaming_link(config["url"])
        url = config["url"] if streaming else validate_url(config["url"])
        from social_media import is_social

        if not streaming and not is_social(url):
            from media_links import prepare_link

            config['url'] = url
            finished, url = prepare_link(config, emit, ask_duplicate)
            if finished:
                return 0
            config['url'] = url
        if config["mode"] in ("photos", "social") or is_social(url):
            if streaming:
                raise ValueError("Escolha um formato de áudio para links de música.")
            from social_media import download_post, access_error

            try:
                if download_post(config, emit, ask_duplicate, choose=ask_media):
                    return 0
            except Exception as exc:
                raise ValueError(access_error(exc)) from exc
        if not binaries(config.get("ffmpeg", "")):
            raise ValueError(
                "FFmpeg e ffprobe não encontrados. Instale-os ou selecione a pasta bin na interface."
            )
        Path(config["folder"]).mkdir(parents=True, exist_ok=True)
        if streaming:
            from matching import resolve_youtube
            from tagging import optional_cover

            emit("stage", message="Consultando metadados da música…")
            client = MetadataClient(
                config.get("spotify_client_id", ""),
                config.get("spotify_client_secret", ""),
            )
            try:
                from spotify_metadata import spotify_track

                # Only Spotify records use Spotify cache validation. Other providers
                # are fetched by their own canonical link and identity checks.
                if config.get('catalog_record') and spotify_track(url):
                    from spotify_search import cached_record

                    record = client.complete_spotify(
                        cached_record(config['catalog_record'], url),
                        choose=ask_catalog,
                        automatic=bool(config.get('auto_metadata')),
                    )
                else:
                    record = client.resolve(
                        url,
                        choose=ask_catalog,
                        selected_catalog_url=config.get("selected_catalog_url"),
                        **({"automatic": True} if config.get("auto_metadata") else {}),
                    )
            finally:
                client.close()
            from spotify_metadata import source_label

            emit(
                "log",
                message="Metadados e capa: "
                + source_label(record)
                + " • "
                + record["source_url"],
            )
            if config["mode"] == "flac":
                if config.get("review_metadata"):
                    record = ask_review(record)
                from lossless_source import download_flac

                return download_flac(config, record, emit, ask_version, ask_duplicate)
            emit("stage", message="Procurando uma versão correspondente no YouTube…")
            match = resolve_youtube(
                record,
                session_logger,
                ask_version,
                automatic=bool(config.get("auto_match")),
                confirm=bool(config.get("confirm_version")),
                review_failed_match=bool(config.get("review_failed_youtube_match")),
            )
            url = match["source_url"]
            emit(
                "log",
                message=f"Selecionado: {match['title']} • {url} • similaridade {match['match_score']:.0%}",
            )
            if config.get("review_metadata"):
                emit("stage", message="Aguardando revisão dos metadados…")
                record = ask_review(record, audio_source=url)
            emit("stage", message="Obtendo a capa…")
            if record.get("cover_path"):
                from review import local_cover

                cover = local_cover(record["cover_path"])
            else:
                cover = optional_cover(record.get("cover_url"), emit)
            config = dict(
                config,
                playlist=False,
                output_artist=record["artists"][0],
                output_title=record["title"],
            )
            if config["mode"] in ("video", "mp4", "original"):
                config["mode"] = "mp3" if config["mode"] in ("video", "mp4") else "m4a"
        from file_output import destination, publish

        output_folder = destination(config, record)
        destination_config = dict(config)
        # Keep resumable intermediates separate from complete user files.
        identity = json.dumps(
            {
                k: config.get(k)
                for k in (
                    "url",
                    "mode",
                    "audio_quality",
                    "height",
                    "fps",
                    "output_artist",
                    "output_title",
                    "work_id",
                    "_identity",
                )
            },
            sort_keys=True,
        )
        staging = (
            output_folder
            / ".onda-work"
            / hashlib.sha256(identity.encode()).hexdigest()[:20]
        )
        staging.mkdir(parents=True, exist_ok=True)
        config = dict(config, folder=str(staging))
        last_update = 0.0
        saved = []

        def progress(data):
            nonlocal last_update
            now = time.monotonic()
            if data["status"] == "downloading" and now - last_update < 0.15:
                return
            last_update = now
            info = data.get("info_dict", {})
            emit(
                "progress",
                status=data["status"],
                title=info.get("title", ""),
                downloaded=data.get("downloaded_bytes", 0),
                total=data.get("total_bytes") or data.get("total_bytes_estimate"),
                speed=data.get("speed"),
                eta=data.get("eta"),
                index=info.get("playlist_index"),
                count=info.get("playlist_count"),
            )

        def postprocess(data):
            emit("processing", title=data.get("info_dict", {}).get("title", ""))

        class CaptureFile(PostProcessor):
            def run(self, info):
                path = info.get("filepath") or info.get("_filename")
                if path and Path(path).is_file():
                    sidecar = None
                    from video_limits import enforce_video_limits

                    enforce_video_limits(path, config, emit)
                    if config.get("normalize_volume"):
                        from audio_library import normalize_audio

                        normalize_audio(path, config, emit)
                    if record:
                        from tagging import apply_tags

                        emit("stage", message="Gravando metadados e capa no arquivo…")
                        sidecar = apply_tags(path, record, match, cover)
                        emit(
                            "log", message="Metadados e origem registrados: " + sidecar
                        )
                    target_folder = destination(destination_config, record, info=info)
                    final, skipped = publish(
                        path,
                        target_folder,
                        config.get("duplicate_policy", "keep"),
                        ask_duplicate,
                        config=destination_config,
                        record=record,
                        info=info,
                    )
                    if sidecar:
                        if skipped:
                            Path(sidecar).unlink(missing_ok=True)
                        else:
                            os.replace(sidecar, final + ".metadata.json")
                    if skipped:
                        Path(path).unlink(missing_ok=True)
                        emit("log", message="Arquivo existente mantido: " + final)
                    saved.append(final)
                    emit(
                        "file",
                        path=final,
                        size=Path(final).stat().st_size,
                        skipped=skipped,
                        mode=(
                            Path(final).suffix.lstrip(".").upper()
                            if config["mode"] == "social"
                            else config["mode"].upper()
                        ),
                    )
                return [], info

        class EstimateSize(PostProcessor):
            def run(self, info):
                from size_estimate import estimate_size

                size, reason = estimate_size(
                    info, config, len(cover[0]) if cover else 0
                )
                emit(
                    "estimate",
                    size=size,
                    reason=reason,
                    title=info.get("title"),
                    playlist=bool(config.get("playlist")),
                    fps=info.get("fps"),
                )
                return [], info

        class VerifyRecording(PostProcessor):
            def run(self, info):
                from matching import revalidate_match

                revalidate_match(record, match, info)
                return [], info

        class PrepareDirectMetadata(PostProcessor):
            def run(self, info):
                nonlocal record, match, cover, output_folder
                from metadata import base_record
                from review import local_cover
                from tagging import optional_cover

                record = base_record(
                    "YouTube" if info.get("extractor_key") == "Youtube" else "Fonte",
                    str(info.get("id") or "audio"),
                    info.get("webpage_url") or url,
                    "Metadados informados pela fonte",
                )
                record.update(
                    title=info.get("track") or info.get("title") or "Música",
                    artists=[
                        info.get("artist")
                        or info.get("uploader")
                        or info.get("channel")
                        or "Artista desconhecido"
                    ],
                    album=info.get("album"),
                    duration_ms=(info.get("duration") or 0) * 1000,
                    cover_url=info.get("thumbnail"),
                )
                match = {
                    "source_url": info.get("webpage_url") or url,
                    "title": info.get("title"),
                    "selection": "user",
                    "match_score": None,
                }
                record = ask_review(record, audio_source=match["source_url"])
                cover = (
                    local_cover(record["cover_path"])
                    if record.get("cover_path")
                    else optional_cover(record.get("cover_url"), emit)
                )
                info["artist"], info["track"] = record["artists"][0], record["title"]
                output_folder = destination(destination_config, record)
                return [], info

        options = build_options(config)
        options.update(
            logger=session_logger,
            progress_hooks=[progress],
            postprocessor_hooks=[postprocess],
        )

        def configure(downloader):
            if session_logger.youtube_cookiejar is not None:
                downloader.cookiejar = session_logger.youtube_cookiejar
            if streaming and match:
                downloader.add_post_processor(
                    VerifyRecording(downloader), when="before_dl"
                )
            if (
                not streaming
                and config.get("review_metadata")
                and config["mode"] in ("mp3", "m4a", "flac")
            ):
                downloader.add_post_processor(
                    PrepareDirectMetadata(downloader), when="pre_process"
                )
            downloader.add_post_processor(EstimateSize(downloader), when="before_dl")
            if config["mode"] in ("mp3", "m4a"):
                from audio_quality import AudioQualityPP

                downloader.add_post_processor(
                    AudioQualityPP(downloader, audio_bitrate(config), config["mode"])
                )
            downloader.add_post_processor(CaptureFile(downloader), when="after_move")

        if streaming:
            from catalog_recovery import download_recording

            def attempt_recording(selected):
                nonlocal match, url
                if selected.get('id') != match.get('id'):
                    emit(
                        'log',
                        message=f"Selecionado: {selected['title']} • {selected['source_url']} • similaridade {selected['match_score']:.0%}",
                    )
                match = selected
                url = selected['source_url']
                return download_with_recovery(url, options, configure, saved)

            code = download_recording(
                record,
                match,
                session_logger,
                ask_version,
                attempt_recording,
                saved,
                automatic=bool(config.get('auto_match')),
                confirm=bool(config.get('confirm_version')),
                review_failed_match=bool(config.get('review_failed_youtube_match')),
            )
        else:
            code = download_with_recovery(url, options, configure, saved)
        if code or not saved:
            raise RuntimeError(
                "Nenhum arquivo concluído ou parte da playlist falhou. Veja os detalhes."
            )
        if config.get("_cleanup_work"):
            from file_output import cleanup_completed_work

            if not cleanup_completed_work(staging, destination_config["folder"]):
                emit(
                    "log",
                    message="O download foi concluído, mas alguns arquivos temporários não puderam ser removidos.",
                )
        else:
            try:
                staging.rmdir()
                staging.parent.rmdir()
            except OSError:
                pass
        emit("done", files=saved)
        return 0
    except Exception as exc:
        message = str(exc)
        from social_media import is_social, access_error

        if (
            is_social(config.get("url", ""))
            and config.get("mode") not in ("photos", "social")
            and any(
                word in message.lower()
                for word in (
                    "403",
                    "401",
                    "login",
                    "log in",
                    "private",
                    "ip address is blocked",
                )
            )
        ):
            message = access_error(exc)
        emit("error", message=message)
        return 1


def stop_process(process: subprocess.Popen):
    """Terminate this job and its FFmpeg children, including during conversion."""
    if process.poll() is not None:
        return
    if os.name == "nt":
        result = subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if result.returncode and process.poll() is None:
            process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


if __name__ == "__main__":
    try:
        configuration = json.loads(sys.stdin.readline())
    except (ValueError, OSError) as error:
        emit("error", message=str(error))
        sys.exit(1)
    sys.exit(run_worker(configuration))
