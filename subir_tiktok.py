import glob
import json
import os
import sys
import requests


def obtener_ruta_video() -> str:
    ruta_env = os.getenv("VIDEO_PATH", "").strip()
    if ruta_env and os.path.exists(ruta_env):
        return os.path.abspath(ruta_env)

    for nombre in ("video_final.mp4", "final.mp4", "reel.mp4", "short.mp4", "output.mp4"):
        if os.path.exists(nombre):
            return os.path.abspath(nombre)

    candidatos = [
        ruta
        for ruta in glob.glob("**/*.mp4", recursive=True)
        if not ruta.startswith((".git", "venv", ".venv", "env"))
    ]
    if not candidatos:
        print("ERROR: No se encontró ningún archivo .mp4 para subir a TikTok.")
        sys.exit(1)

    return os.path.abspath(max(candidatos, key=os.path.getmtime))


def ajustar_limite_tiktok(texto: str, max_len: int = 86) -> str:
    texto = " ".join(texto.split()).strip()
    if len(texto) <= max_len:
        return texto
    recortado = texto[:max_len].rsplit(" ", 1)[0].strip()
    return recortado if recortado else texto[:max_len]


def construir_caption(ruta_metadatos: str = "metadatos_redes.json") -> str:
    por_defecto = "Claves de importación y aduanas #logistica #importacion"
    if not os.path.exists(ruta_metadatos):
        return ajustar_limite_tiktok(por_defecto)
    try:
        with open(ruta_metadatos, "r", encoding="utf-8") as f:
            datos = json.load(f)
    except Exception:
        return ajustar_limite_tiktok(por_defecto)

    bloque = datos.get("tiktok") if isinstance(datos.get("tiktok"), dict) else datos
    caption_directo = (
        bloque.get("tiktok_caption")
        or datos.get("contenido", {}).get("tiktok_caption")
        or bloque.get("caption")
        or ""
    ).strip()

    texto = caption_directo if caption_directo else (bloque.get("titulo") or por_defecto)
    return ajustar_limite_tiktok(texto, max_len=86)


def main():
    api_key = os.getenv("MUT_API_KEY", "").strip()
    account_id = os.getenv("TIKTOK_ACCOUNT_ID", "").strip()

    if not api_key or not account_id:
        print("ERROR: Faltan MUT_API_KEY o TIKTOK_ACCOUNT_ID.")
        sys.exit(1)

    video_path = obtener_ruta_video()
    caption = construir_caption("metadatos_redes.json")

    print(f"[1/2] Subiendo '{os.path.basename(video_path)}' a TikTok ({len(caption)} caracteres): {caption}")
    url = "https://api.multi-upload-tool.com/api/v1/upload"

    try:
        with open(video_path, "rb") as f:
            response = requests.post(
                url,
                headers={"x-api-key": api_key},
                files={"video": (os.path.basename(video_path), f, "video/mp4")},
                data={
                    "accountId": account_id,
                    "title": caption,
                    "privacy_level": "PUBLIC_TO_EVERYONE",
                },
                timeout=180,
            )
    except Exception as e:
        print(f"ERROR de conexión al subir a TikTok: {e}")
        sys.exit(1)

    print(f"[2/2] Respuesta del servidor (HTTP {response.status_code}): {response.text}")
    if response.status_code not in (200, 201, 202):
        sys.exit(1)

    print("ÉXITO: Vídeo enviado a TikTok correctamente.")


if __name__ == "__main__":
    main()
