import glob
import json
import os
import sys
import time
import urllib.parse
import requests

LINKEDIN_API_VERSION = "202610"


def obtener_headers(access_token: str, json_content: bool = True) -> dict:
    headers = {
        "Authorization": f"Bearer {access_token}",
        "X-Restli-Protocol-Version": "2.0.0",
        "Linkedin-Version": LINKEDIN_API_VERSION,
    }
    if json_content:
        headers["Content-Type"] = "application/json"
    return headers


def obtener_ruta_video() -> str:
    """Busca automáticamente el vídeo .mp4 generado más reciente en el repositorio."""
    ruta_env = os.getenv("VIDEO_PATH", "").strip()
    if ruta_env and os.path.exists(ruta_env):
        return ruta_env

    nombres_prioritarios = [
        "video_final.mp4",
        "final.mp4",
        "reel.mp4",
        "short.mp4",
        "output.mp4",
    ]
    for nombre in nombres_prioritarios:
        if os.path.exists(nombre):
            return nombre

    candidatos = [
        ruta
        for ruta in glob.glob("**/*.mp4", recursive=True)
        if not ruta.startswith((".git", "venv", ".venv", "env"))
    ]
    if not candidatos:
        print("ERROR: No se encontró ningún archivo .mp4 para subir a LinkedIn.")
        sys.exit(1)

    return max(candidatos, key=os.path.getmtime)


def construir_texto_y_titulo(ruta_metadatos: str = "metadatos_redes.json") -> tuple[str, str]:
    """Lee metadatos_redes.json (si existe) y prepara el texto y título del post."""
    if not os.path.exists(ruta_metadatos):
        print("AVISO: No se encontró metadatos_redes.json. Se usará un texto por defecto.")
        return "Nuevo vídeo disponible. #actualidad #noticias", "Nuevo vídeo"

    try:
        with open(ruta_metadatos, "r", encoding="utf-8") as f:
            datos = json.load(f)
    except Exception as e:
        print(f"AVISO: Error leyendo {ruta_metadatos} ({e}). Se usará texto por defecto.")
        return "Nuevo vídeo disponible. #actualidad #noticias", "Nuevo vídeo"

    bloque = datos.get("linkedin") if isinstance(datos.get("linkedin"), dict) else datos

    titulo = (bloque.get("titulo") or bloque.get("title") or "Nuevo vídeo").strip()
    texto_directo = (
        bloque.get("linkedin_text")
        or bloque.get("caption")
        or ""
    ).strip()

    if texto_directo:
        texto = texto_directo
    else:
        descripcion = (
            bloque.get("descripcion")
            or bloque.get("description")
            or ""
        ).strip()
        hashtags = bloque.get("hashtags") or ""
        if isinstance(hashtags, list):
            hashtags = " ".join(
                tag if str(tag).startswith("#") else f"#{tag}" for tag in hashtags
            )
        hashtags = str(hashtags).strip()

        partes = [p for p in [titulo, descripcion, hashtags] if p]
        texto = "\n\n".join(partes) if partes else "Nuevo vídeo disponible."

    # Límites oficiales de LinkedIn: 3000 caracteres en comentario y 200 en título de vídeo
    return texto[:3000], titulo[:200]


def obtener_author_urn(access_token: str) -> str:
    """Obtiene el URN del perfil personal usando OpenID Connect (/v2/userinfo)."""
    res = requests.get(
        "https://api.linkedin.com/v2/userinfo",
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=30,
    )
    if res.status_code != 200:
        print(f"ERROR al obtener perfil de LinkedIn ({res.status_code}): {res.text}")
        sys.exit(1)

    data = res.json()
    sub = data.get("sub", "").strip()
    if not sub:
        print(f"ERROR: No se encontró el campo 'sub' en userinfo: {data}")
        sys.exit(1)

    nombre = data.get("name", "Usuario")
    print(f"      Perfil autenticado: {nombre} (urn:li:person:{sub})")
    return f"urn:li:person:{sub}"


def publicar_video_linkedin(video_path: str, texto: str, titulo: str, access_token: str) -> str:
    """Sube el archivo MP4 por bloques a LinkedIn Videos API y publica el post."""
    file_size = os.path.getsize(video_path)
    print(f"[1/5] Obteniendo identificador de perfil en LinkedIn...")
    author_urn = obtener_author_urn(access_token)

    print(f"[2/5] Inicializando subida de vídeo ({video_path} - {file_size / (1024 * 1024):.2f} MB)...")
    init_payload = {
        "initializeUploadRequest": {
            "owner": author_urn,
            "fileSizeBytes": file_size,
            "uploadCaptions": False,
            "uploadThumbnail": False,
        }
    }
    init_res = requests.post(
        "https://api.linkedin.com/rest/videos?action=initializeUpload",
        headers=obtener_headers(access_token, json_content=True),
        json=init_payload,
        timeout=60,
    )
    if init_res.status_code != 200:
        print(f"ERROR al inicializar subida ({init_res.status_code}): {init_res.text}")
        sys.exit(1)

    init_value = init_res.json().get("value", {})
    video_urn = init_value.get("video")
    upload_token = init_value.get("uploadToken", "")
    upload_instructions = init_value.get("uploadInstructions", [])

    if not video_urn or not upload_instructions:
        print(f"ERROR: Respuesta incompleta de LinkedIn al inicializar: {init_res.text}")
        sys.exit(1)

    print(f"      Subida inicializada (URN: {video_urn}, bloques: {len(upload_instructions)}).")

    print("[3/5] Transfiriendo archivo de vídeo a LinkedIn...")
    etags = []
    with open(video_path, "rb") as f:
        for idx, instruccion in enumerate(upload_instructions, start=1):
            upload_url = instruccion["uploadUrl"]
            first_byte = int(instruccion["firstByte"])
            last_byte = int(instruccion["lastByte"])
            chunk_size = last_byte - first_byte + 1

            f.seek(first_byte)
            chunk = f.read(chunk_size)

            part_res = requests.put(
                upload_url,
                headers={"Content-Type": "application/octet-stream"},
                data=chunk,
                timeout=300,
            )
            if part_res.status_code not in (200, 201):
                print(f"ERROR subiendo bloque {idx}: {part_res.status_code} - {part_res.text}")
                sys.exit(1)

            etag = part_res.headers.get("ETag") or part_res.headers.get("etag")
            if not etag:
                print(f"ERROR: LinkedIn no devolvió ETag en el bloque {idx}.")
                sys.exit(1)

            etags.append(etag.strip('"'))
            print(f"      Bloque {idx}/{len(upload_instructions)} subido.")

    print("[4/5] Finalizando subida y esperando procesamiento...")
    finalize_payload = {
        "finalizeUploadRequest": {
            "video": video_urn,
            "uploadToken": upload_token,
            "uploadedPartIds": etags,
        }
    }
    fin_res = requests.post(
        "https://api.linkedin.com/rest/videos?action=finalizeUpload",
        headers=obtener_headers(access_token, json_content=True),
        json=finalize_payload,
        timeout=60,
    )
    if fin_res.status_code != 200:
        print(f"ERROR al finalizar subida ({fin_res.status_code}): {fin_res.text}")
        sys.exit(1)

    encoded_urn = urllib.parse.quote(video_urn, safe="")
    status_url = f"https://api.linkedin.com/rest/videos/{encoded_urn}"

    for intento in range(1, 31):
        time.sleep(6)
        st_res = requests.get(
            status_url,
            headers=obtener_headers(access_token, json_content=False),
            timeout=30,
        )
        if st_res.status_code != 200:
            print(f"      Intento {intento}/30 -> Consultando estado ({st_res.status_code})...")
            continue

        estado = st_res.json().get("status", "DESCONOCIDO")
        print(f"      Intento {intento}/30 -> Estado del vídeo: {estado}")

        if estado == "AVAILABLE":
            break
        if estado in ("PROCESSING_FAILED", "DELETED"):
            print(f"ERROR: LinkedIn falló al procesar el vídeo: {st_res.text}")
            sys.exit(1)
    else:
        print("ERROR: Tiempo de espera agotado procesando el vídeo en LinkedIn.")
        sys.exit(1)

    print("[5/5] Publicando post con vídeo en LinkedIn...")
    post_payload = {
        "author": author_urn,
        "commentary": texto,
        "visibility": "PUBLIC",
        "distribution": {
            "feedDistribution": "MAIN_FEED",
            "targetEntities": [],
            "thirdPartyDistributionChannels": [],
        },
        "content": {
            "media": {
                "title": titulo,
                "id": video_urn,
            }
        },
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    post_res = requests.post(
        "https://api.linkedin.com/rest/posts",
        headers=obtener_headers(access_token, json_content=True),
        json=post_payload,
        timeout=60,
    )
    if post_res.status_code not in (200, 201):
        print(f"ERROR al publicar post ({post_res.status_code}): {post_res.text}")
        sys.exit(1)

    post_id = post_res.headers.get("x-restli-id", "OK")
    print(f"ÉXITO: Vídeo publicado en LinkedIn correctamente. Post ID: {post_id}")
    return post_id


def main():
    access_token = os.getenv("LINKEDIN_ACCESS_TOKEN", "").strip()
    if not access_token:
        print("ERROR: Falta la variable de entorno LINKEDIN_ACCESS_TOKEN en GitHub Secrets.")
        sys.exit(1)

    video_path = obtener_ruta_video()
    texto, titulo = construir_texto_y_titulo("metadatos_redes.json")
    publicar_video_linkedin(video_path, texto, titulo, access_token)


if __name__ == "__main__":
    main()
