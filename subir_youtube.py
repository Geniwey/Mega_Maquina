import glob
import json
import logging
import os
import sys
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(message)s",
    stream=sys.stdout,
)
log = logging.getLogger("subir_youtube")

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def obtener_ruta_video() -> str:
    ruta_env = os.getenv("VIDEO_PATH", "").strip()
    if ruta_env and os.path.exists(ruta_env):
        return ruta_env

    for nombre in ("video_final.mp4", "final.mp4", "short.mp4", "output.mp4"):
        if os.path.exists(nombre):
            return nombre

    candidatos = [
        r for r in glob.glob("**/*.mp4", recursive=True)
        if not r.startswith((".git", "venv", ".venv", "env"))
    ]
    if not candidatos:
        log.error("❌ No se encontró ningún archivo .mp4 para subir a YouTube.")
        sys.exit(1)

    return max(candidatos, key=os.path.getmtime)


def obtener_metadatos_youtube(ruta_metadatos: str = "metadatos_redes.json") -> tuple[str, str, list[str]]:
    titulo = "Claves de Importación y Logística Internacional #Shorts"
    descripcion = "Evita sobrecostes y retenciones en aduanas. #Shorts #logistica #importacion #comercioexterior"
    tags = ["logistica", "importacion", "comercio exterior", "aduanas", "Shorts"]

    if not os.path.exists(ruta_metadatos):
        return titulo, descripcion, tags

    try:
        with open(ruta_metadatos, "r", encoding="utf-8") as f:
            datos = json.load(f)
    except Exception as e:
        log.warning(f"⚠️ No se pudo leer {ruta_metadatos}: {e}")
        return titulo, descripcion, tags

    contenido = datos.get("contenido") if isinstance(datos.get("contenido"), dict) else datos
    yt_seo = contenido.get("youtube_seo") if isinstance(contenido.get("youtube_seo"), dict) else {}

    raw_titulo = (yt_seo.get("title") or datos.get("titulo") or titulo).strip()
    if "#shorts" not in raw_titulo.lower():
        raw_titulo = f"{raw_titulo} #Shorts"
    titulo = raw_titulo[:100]

    raw_desc = (yt_seo.get("description") or datos.get("descripcion") or descripcion).strip()
    enlace = (datos.get("enlace_hotmart") or datos.get("enlace") or "").strip()
    if enlace and enlace not in raw_desc:
        raw_desc = f"{raw_desc}\n\nRecurso completo aquí: {enlace}"
    if "#shorts" not in raw_desc.lower():
        raw_desc = f"{raw_desc}\n\n#Shorts"
    descripcion = raw_desc[:4900]

    return titulo, descripcion, tags


def main():
    client_id = os.getenv("YT_CLIENT_ID", "").strip()
    client_secret = os.getenv("YT_CLIENT_SECRET", "").strip()
    refresh_token = os.getenv("YT_REFRESH_TOKEN", "").strip()
    privacidad = os.getenv("YT_PRIVACY", "public").strip() or "public"

    if not client_id or not client_secret or not refresh_token:
        log.error("❌ Faltan secretos de YouTube (YT_CLIENT_ID, YT_CLIENT_SECRET o YT_REFRESH_TOKEN).")
        sys.exit(1)

    video_path = obtener_ruta_video()
    titulo, descripcion, tags = obtener_metadatos_youtube("metadatos_redes.json")

    try:
        creds = Credentials(
            token=None,
            refresh_token=refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=client_id,
            client_secret=client_secret,
            scopes=SCOPES,
        )
        creds.refresh(Request())
        youtube = build("youtube", "v3", credentials=creds)

        body = {
            "snippet": {
                "title": titulo,
                "description": descripcion,
                "tags": tags,
                "categoryId": "22",
                "defaultLanguage": "es",
            },
            "status": {
                "privacyStatus": privacidad,
                "selfDeclaredMadeForKids": False,
            },
        }

        log.info(f"📺 Subiendo Short a YouTube ({privacidad}): '{titulo}'...")
        media = MediaFileUpload(video_path, mimetype="video/mp4", chunksize=1024 * 1024, resumable=True)
        request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

        response = None
        while response is None:
            _, response = request.next_chunk()

        video_id = response.get("id", "OK")
        log.info(f"✅ ÉXITO: Short publicado en YouTube. Video ID: {video_id}")

    except HttpError as e:
        log.error(f"❌ Error de API de YouTube: {e}")
        sys.exit(1)
    except Exception as e:
        log.error(f"❌ Error subiendo a YouTube: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
