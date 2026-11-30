import datetime
import json
import math
import os
import sys
import time
import requests


def obtener_autor_urn(token: str) -> str:
    headers = {"Authorization": f"Bearer {token}"}
    r = requests.get("https://api.linkedin.com/v2/userinfo", headers=headers, timeout=20)
    if r.status_code == 200 and r.json().get("sub"):
        data = r.json()
        urn = f"urn:li:person:{data['sub']}"
        print(f"      Perfil autenticado: {data.get('name', 'CIFDEF')} ({urn})")
        return urn

    r2 = requests.get("https://api.linkedin.com/v2/me", headers=headers, timeout=20)
    if r2.status_code == 200 and r2.json().get("id"):
        urn = f"urn:li:person:{r2.json()['id']}"
        print(f"      Perfil autenticado: {urn}")
        return urn

    print(f"ERROR autenticando en LinkedIn: {r.text}")
    sys.exit(1)


def leer_texto_linkedin(ruta: str = "metadatos_redes.json") -> tuple[str, str]:
    titulo = "Protocolo Operativo de Importación y Aduanas | CIFDEF"
    texto = (
        "En comercio exterior, el coste real no está en la factura del proveedor, "
        "sino en lo que ocurre cuando el contenedor toca puerto sin la documentación revisada.\n\n"
        "Guía completa aquí: https://pay.hotmart.com/S107833203M?checkoutMode=10"
    )
    if os.path.exists(ruta):
        try:
            with open(ruta, "r", encoding="utf-8") as f:
                datos = json.load(f)
            contenido = datos.get("contenido", datos)
            li = datos.get("linkedin", {})
            titulo = (datos.get("titulo") or titulo).strip()
            texto = (li.get("linkedin_story") or contenido.get("linkedin_story") or texto).strip()
        except Exception:
            pass
    return titulo[:120], texto[:2900]


def publicar_carrusel_pdf(token: str, autor_urn: str, pdf_path: str, titulo: str, texto: str) -> bool:
    print(f"[2/4] Inicializando subida de Carrusel PDF ({os.path.basename(pdf_path)})...")
    headers_rest = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "LinkedIn-Version": "202501",
        "X-Restli-Protocol-Version": "2.0.0",
    }

    init_r = requests.post(
        "https://api.linkedin.com/rest/documents?action=initializeUpload",
        headers=headers_rest,
        json={"initializeUploadRequest": {"owner": autor_urn}},
        timeout=30,
    )
    if init_r.status_code not in (200, 201):
        print(f"AVISO: LinkedIn Documents API no disponible ({init_r.status_code}); cambiando a Vídeo nativo.")
        return False

    value = init_r.json().get("value", {})
    upload_url = value.get("uploadUrl")
    doc_urn = value.get("document")
    if not upload_url or not doc_urn:
        return False

    print("[3/4] Subiendo PDF del carrusel a LinkedIn...")
    with open(pdf_path, "rb") as f:
        up_r = requests.put(
            upload_url,
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/pdf"},
            data=f.read(),
            timeout=60,
        )
    if up_r.status_code not in (200, 201):
        print(f"AVISO: Error subiendo binario PDF ({up_r.status_code}); cambiando a Vídeo nativo.")
        return False

    time.sleep(4)
    print("[4/4] Publicando post con Carrusel PDF en LinkedIn...")
    post_payload = {
        "author": autor_urn,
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
                "id": doc_urn,
            }
        },
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }

    pub_r = requests.post(
        "https://api.linkedin.com/rest/posts",
        headers=headers_rest,
        json=post_payload,
        timeout=30,
    )
    if pub_r.status_code in (200, 201):
        post_id = pub_r.headers.get("x-restli-id", doc_urn)
        print(f"ÉXITO: Carrusel PDF publicado en LinkedIn correctamente. Post ID: {post_id}")
        return True

    print(f"AVISO: No se pudo publicar el carrusel ({pub_r.text}); cambiando a Vídeo nativo.")
    return False


def publicar_video_linkedin(token: str, autor_urn: str, video_path: str, texto: str) -> None:
    file_size = os.path.getsize(video_path)
    tamano_mb = file_size / (1024 * 1024)
    print(f"[2/5] Inicializando subida de vídeo ({os.path.basename(video_path)} - {tamano_mb:.2f} MB)...")

    headers_json = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "X-Restli-Protocol-Version": "2.0.0",
    }

    reg_payload = {
        "registerUploadRequest": {
            "recipes": ["urn:li:digitalmediaRecipe:feedshare-video"],
            "owner": autor_urn,
            "serviceRelationships": [
                {"relationshipType": "OWNER", "identifier": "urn:li:userGeneratedContent"}
            ],
        }
    }
    reg = requests.post(
        "https://api.linkedin.com/v2/assets?action=registerUpload",
        headers=headers_json,
        json=reg_payload,
        timeout=30,
    )
    if reg.status_code not in (200, 201):
        print(f"ERROR registrando subida en LinkedIn: {reg.text}")
        sys.exit(1)

    val = reg.json()["value"]
    asset_urn = val["asset"]
    upload_mechanism = val["uploadMechanism"]["com.linkedin.digitalmedia.uploading.MediaUploadHttpRequest"]
    upload_url = upload_mechanism["uploadUrl"]

    chunk_size = 4 * 1024 * 1024
    total_bloques = math.ceil(file_size / chunk_size)
    print(f"      Subida inicializada (URN: {asset_urn}, bloques: {total_bloques}).")

    print("[3/5] Transfiriendo archivo de vídeo a LinkedIn...")
    with open(video_path, "rb") as f:
        for i in range(total_bloques):
            chunk = f.read(chunk_size)
            up = requests.put(
                upload_url,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/octet-stream",
                },
                data=chunk,
                timeout=120,
            )
            if up.status_code not in (200, 201):
                print(f"ERROR subiendo bloque {i+1}: {up.text}")
                sys.exit(1)
            print(f"      Bloque {i+1}/{total_bloques} subido.")

    print("[4/5] Esperando procesamiento en LinkedIn...")
    asset_id = asset_urn.split(":")[-1]
    for intento in range(1, 31):
        st = requests.get(
            f"https://api.linkedin.com/v2/assets/{asset_id}",
            headers={"Authorization": f"Bearer {token}"},
            timeout=20,
        )
        estado = "AVAILABLE"
        if st.status_code == 200:
            recipes = st.json().get("recipes", [])
            if recipes:
                estado = recipes[0].get("status", "AVAILABLE")
        print(f"      Intento {intento}/30 -> Estado del vídeo: {estado}")
        if estado == "AVAILABLE":
            break
        time.sleep(3)

    print("[5/5] Publicando post con vídeo en LinkedIn...")
    ugc_payload = {
        "author": autor_urn,
        "lifecycleState": "PUBLISHED",
        "specificContent": {
            "com.linkedin.ugc.ShareContent": {
                "shareCommentary": {"text": texto},
                "shareMediaCategory": "VIDEO",
                "media": [{"status": "READY", "media": asset_urn}],
            }
        },
        "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"},
    }
    pub = requests.post(
        "https://api.linkedin.com/v2/ugcPosts",
        headers=headers_json,
        json=ugc_payload,
        timeout=30,
    )
    if pub.status_code not in (200, 201):
        print(f"ERROR publicando post en LinkedIn: {pub.text}")
        sys.exit(1)

    print(f"ÉXITO: Vídeo publicado en LinkedIn correctamente. Post ID: {pub.json().get('id', asset_urn)}")


def main():
    token = os.getenv("LINKEDIN_ACCESS_TOKEN", "").strip()
    modo = os.getenv("LINKEDIN_MODE", "auto").strip().lower()
    if not token:
        print("ERROR: Falta LINKEDIN_ACCESS_TOKEN.")
        sys.exit(1)

    print("[1/5] Obteniendo identificador de perfil en LinkedIn...")
    autor_urn = obtener_autor_urn(token)
    titulo, texto = leer_texto_linkedin("metadatos_redes.json")

    # Lunes (0), Miércoles (2), Viernes (4) -> Carrusel PDF; Martes/Jueves -> Vídeo
    dia = datetime.datetime.utcnow().weekday()
    toca_pdf = (modo == "pdf") or (modo == "auto" and dia in (0, 2, 4))

    if toca_pdf and os.path.exists("linkedin_carrusel.pdf"):
        if publicar_carrusel_pdf(token, autor_urn, "linkedin_carrusel.pdf", titulo, texto):
            return

    if not os.path.exists("video_final.mp4"):
        print("ERROR: No se encontró video_final.mp4 para publicar en LinkedIn.")
        sys.exit(1)

    publicar_video_linkedin(token, autor_urn, "video_final.mp4", texto)


if __name__ == "__main__":
    main()
