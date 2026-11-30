import datetime
import json
import os
import sys
import time
import requests


def obtener_api_base(token: str) -> tuple[str, str]:
    if token.startswith("IGAA"):
        return "https://graph.instagram.com/v21.0", "https://rupload.facebook.com/ig-api-upload/v21.0"
    return "https://graph.facebook.com/v21.0", "https://rupload.facebook.com/ig-api-upload/v21.0"


def leer_captions(ruta: str = "metadatos_redes.json") -> tuple[str, str]:
    reel_cap = "Claves prácticas para importar sin sobrecostes ni bloqueos en aduanas. Comenta ADUANA y te paso la guía completa. #comercioexterior #importacion #logistica"
    post_cap = "Guarda este post antes de tu próxima importación. Comenta ADUANA y te envío la guía completa por privado. #importacion #aduanas #logistica"
    if not os.path.exists(ruta):
        return reel_cap, post_cap
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            datos = json.load(f)
        contenido = datos.get("contenido", datos)
        ig = datos.get("instagram", {})
        reel_cap = (ig.get("ig_reel_caption") or contenido.get("ig_reel_caption") or reel_cap).strip()
        post_cap = (
            ig.get("ig_post_caption")
            or contenido.get("ig_post", {}).get("caption")
            or post_cap
        ).strip()
    except Exception:
        pass
    return reel_cap[:2200], post_cap[:2200]


def subir_imagen_temporal(ruta_img: str) -> str:
    """Sube ig_post_estatico.jpg a un alojamiento HTTPS gratuito para que Meta Graph API la descargue."""
    try:
        with open(ruta_img, "rb") as f:
            r = requests.post(
                "https://catbox.moe/user/api.php",
                data={"reqtype": "fileupload"},
                files={"fileToUpload": (os.path.basename(ruta_img), f, "image/jpeg")},
                timeout=45,
            )
        if r.status_code == 200 and r.text.strip().startswith("https://"):
            return r.text.strip()
    except Exception:
        pass

    try:
        with open(ruta_img, "rb") as f:
            r = requests.post(
                "https://litterbox.catbox.moe/resources/internals/api.php",
                data={"reqtype": "fileupload", "time": "24h"},
                files={"fileToUpload": (os.path.basename(ruta_img), f, "image/jpeg")},
                timeout=45,
            )
        if r.status_code == 200 and r.text.strip().startswith("https://"):
            return r.text.strip()
    except Exception:
        pass

    return ""


def esperar_contenedor(api_base: str, container_id: str, token: str) -> bool:
    for intento in range(1, 31):
        r = requests.get(
            f"{api_base}/{container_id}",
            params={"fields": "status_code", "access_token": token},
            timeout=20,
        )
        estado = r.json().get("status_code", "IN_PROGRESS")
        print(f"      Intento {intento}/30 -> Estado: {estado}")
        if estado == "FINISHED":
            return True
        if estado == "ERROR":
            return False
        time.sleep(4)
    return False


def publicar_post_estatico(api_base: str, user_id: str, token: str, ruta_img: str, caption: str) -> bool:
    print("[1/3] Preparando URL pública para Post Estático (ig_post_estatico.jpg)...")
    image_url = subir_imagen_temporal(ruta_img)
    if not image_url:
        print("AVISO: No se pudo obtener URL temporal para la imagen; se publicará como Reel.")
        return False

    print("[2/3] Creando contenedor de imagen en Instagram...")
    r = requests.post(
        f"{api_base}/{user_id}/media",
        data={
            "image_url": image_url,
            "caption": caption,
            "access_token": token,
        },
        timeout=30,
    )
    if r.status_code != 200 or "id" not in r.json():
        print(f"AVISO: Fallo creando contenedor de imagen ({r.text}); cambiando a Reel.")
        return False

    container_id = r.json()["id"]
    if not esperar_contenedor(api_base, container_id, token):
        return False

    print("[3/3] Publicando Post Estático en el Feed...")
    pub = requests.post(
        f"{api_base}/{user_id}/media_publish",
        data={"creation_id": container_id, "access_token": token},
        timeout=30,
    )
    if pub.status_code == 200 and "id" in pub.json():
        print(f"ÉXITO: Post estático publicado en Instagram correctamente. Media ID: {pub.json()['id']}")
        return True
    return False


def publicar_reel(api_base: str, rupload_base: str, user_id: str, token: str, video_path: str, caption: str) -> None:
    tamano_mb = os.path.getsize(video_path) / (1024 * 1024)
    print(f"[1/4] Creando contenedor de Reel en Instagram ({os.path.basename(video_path)} - {tamano_mb:.2f} MB)...")
    r = requests.post(
        f"{api_base}/{user_id}/media",
        data={
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": caption,
            "share_to_feed": "true",
            "access_token": token,
        },
        timeout=30,
    )
    if r.status_code != 200 or "id" not in r.json():
        print(f"ERROR creando contenedor de Reel: {r.text}")
        sys.exit(1)

    container_id = r.json()["id"]
    print(f"      Contenedor creado correctamente (ID: {container_id}).")

    print("[2/4] Subiendo archivo de vídeo binario a los servidores de Meta...")
    file_size = os.path.getsize(video_path)
    with open(video_path, "rb") as f:
        video_bytes = f.read()

    up = requests.post(
        f"{rupload_base}/{container_id}",
        headers={
            "Authorization": f"OAuth {token}",
            "offset": "0",
            "file_size": str(file_size),
            "Content-Type": "application/octet-stream",
        },
        data=video_bytes,
        timeout=180,
    )
    if up.status_code not in (200, 201):
        print(f"ERROR subiendo vídeo a Meta: {up.text}")
        sys.exit(1)
    print("      Vídeo transferido correctamente.")

    print("[3/4] Esperando a que Instagram procese el Reel...")
    if not esperar_contenedor(api_base, container_id, token):
        print("ERROR: Instagram no terminó de procesar el Reel a tiempo.")
        sys.exit(1)

    print("[4/4] Publicando el Reel en el perfil...")
    pub = requests.post(
        f"{api_base}/{user_id}/media_publish",
        data={"creation_id": container_id, "access_token": token},
        timeout=30,
    )
    if pub.status_code != 200 or "id" not in pub.json():
        print(f"ERROR publicando Reel: {pub.text}")
        sys.exit(1)

    print(f"ÉXITO: Reel publicado en Instagram correctamente. Media ID: {pub.json()['id']}")


def main():
    user_id = os.getenv("IG_USER_ID", "").strip()
    token = (os.getenv("IG_ACCESS_TOKEN") or os.getenv("ACCESS_TOKEN") or "").strip()
    modo = os.getenv("IG_MODE", "auto").strip().lower()

    if not user_id or not token:
        print("ERROR: Faltan IG_USER_ID o IG_ACCESS_TOKEN.")
        sys.exit(1)

    api_base, rupload_base = obtener_api_base(token)
    reel_cap, post_cap = leer_captions("metadatos_redes.json")

    # Miércoles (weekday == 2) toca Post Estático; Lunes/Viernes toca Reel
    es_miercoles = datetime.datetime.utcnow().weekday() == 2
    toca_post = (modo == "post") or (modo == "auto" and es_miercoles)

    if toca_post and os.path.exists("ig_post_estatico.jpg"):
        if publicar_post_estatico(api_base, user_id, token, "ig_post_estatico.jpg", post_cap):
            return

    if not os.path.exists("video_final.mp4"):
        print("ERROR: No se encontró video_final.mp4 para publicar en Instagram.")
        sys.exit(1)

    publicar_reel(api_base, rupload_base, user_id, token, "video_final.mp4", reel_cap)


if __name__ == "__main__":
    main()
