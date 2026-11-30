import datetime
import json
import os
import sys
import time
import urllib.parse
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError


def limpiar_enlace(url: str) -> str:
    url = (url or "").strip()
    if "google.com/search" in url and "q=" in url:
        parsed = urllib.parse.urlparse(url)
        params = urllib.parse.parse_qs(parsed.query)
        destino = params.get("q", [""])[0].strip()
        if destino.startswith("http"):
            return destino
    return url or "https://pay.hotmart.com/S107833203M?checkoutMode=10"


def obtener_cola_pines(ruta_metadatos: str = "metadatos_redes.json") -> list[dict]:
    enlace = limpiar_enlace(os.getenv("PINTEREST_LINK", "https://pay.hotmart.com/S107833203M?checkoutMode=10"))
    tablero = os.getenv("PINTEREST_BOARD", "importación").strip()
    pins_meta = []

    if os.path.exists(ruta_metadatos):
        try:
            with open(ruta_metadatos, "r", encoding="utf-8") as f:
                datos = json.load(f)
            pin_block = datos.get("pinterest", {})
            enlace = limpiar_enlace(pin_block.get("enlace") or datos.get("enlace_hotmart") or enlace)
            tablero = (pin_block.get("tablero") or tablero).strip()
            pins_meta = pin_block.get("pins") or datos.get("contenido", {}).get("pinterest_pins") or []
        except Exception:
            pass

    # Lunes (0), Miércoles (2), Viernes (4) -> Pines 1 y 2; Martes/Jueves -> Pin 3
    dia = datetime.datetime.utcnow().weekday()
    indices = [0, 1] if dia in (0, 2, 4) else [2]

    cola = []
    for idx in indices:
        ruta_img = f"pines/pin_{idx+1}.jpg"
        if not os.path.exists(ruta_img):
            continue
        meta = pins_meta[idx] if idx < len(pins_meta) else {}
        cola.append({
            "archivo": os.path.abspath(ruta_img),
            "titulo": (meta.get("title") or f"Guía Práctica de Importación y Aduanas #{idx+1} | CIFDEF")[:100],
            "descripcion": (
                meta.get("description")
                or "Evita sobrecostes CIF, retenciones en aduanas y demoras portuarias. Descarga la guía completa CIFDEF. #importacion #logistica #comercioexterior"
            )[:750],
            "enlace": enlace,
            "tablero": tablero,
        })

    if not cola and os.path.exists("video_final.mp4"):
        cola.append({
            "archivo": os.path.abspath("video_final.mp4"),
            "titulo": "Claves de Importación y Logística Internacional | CIFDEF",
            "descripcion": "Evita sobrecostes en aduanas y mejora tus importaciones. #importacion #logistica #comercioexterior",
            "enlace": enlace,
            "tablero": tablero,
        })

    return cola


def normalizar_cookies(raw_cookies_json: str) -> list[dict]:
    try:
        cookies_crudas = json.loads(raw_cookies_json)
    except json.JSONDecodeError as e:
        print(f"ERROR: PINTEREST_COOKIES no es un JSON válido: {e}")
        sys.exit(1)

    mapa_samesite = {"no_restriction": "None", "none": "None", "lax": "Lax", "strict": "Strict"}
    cookies_limpias = []
    for c in cookies_crudas:
        nombre = c.get("name")
        valor = c.get("value")
        if not nombre or valor is None:
            continue
        samesite = mapa_samesite.get(str(c.get("sameSite") or "Lax").lower(), "Lax")
        secure = True if samesite == "None" else bool(c.get("secure", True))
        pw = {
            "name": nombre,
            "value": str(valor),
            "domain": c.get("domain", ".pinterest.com"),
            "path": c.get("path", "/"),
            "httpOnly": bool(c.get("httpOnly", False)),
            "secure": secure,
            "sameSite": samesite,
        }
        exp = c.get("expirationDate") or c.get("expires")
        if isinstance(exp, (int, float)) and exp > 0:
            pw["expires"] = int(exp)
        cookies_limpias.append(pw)
    return cookies_limpias


def buscar_elemento_visible(page, selectores: list[str]):
    for sel in selectores:
        try:
            for el in page.locator(sel).all():
                if el.is_visible():
                    return el
        except Exception:
            continue
    return None


def seleccionar_tablero(page, nombre_tablero: str) -> None:
    boton_dropdown = buscar_elemento_visible(
        page,
        [
            'button[data-test-id="board-dropdown-select-button"]',
            'div[data-test-id="board-dropdown-select-button"]',
            '[data-test-id="board-dropdown-select-button"]',
            'button:has-text("Elige un tablero")',
            'div[role="button"]:has-text("Elige un tablero")',
            'button:has-text("Selecciona un tablero")',
            'div[role="button"]:has-text("Selecciona un tablero")',
        ],
    )
    if not boton_dropdown:
        return

    boton_dropdown.click()
    time.sleep(2)

    opcion = buscar_elemento_visible(
        page,
        [
            f'div[data-test-id*="board-row"]:has-text("{nombre_tablero}")',
            f'div[role="button"]:has-text("{nombre_tablero}")',
            f'li:has-text("{nombre_tablero}")',
            'div[data-test-id*="board-row"]',
        ],
    )
    if opcion:
        opcion.click()
        print(f"      Tablero seleccionado: {nombre_tablero}")
        time.sleep(1.5)


def publicar_un_pin(page, item: dict, num: int, total: int) -> None:
    print(f"[{num}/{total}] Abriendo creador de Pines para '{os.path.basename(item['archivo'])}'...")
    page.goto("https://es.pinterest.com/pin-creation-tool/", wait_until="domcontentloaded", timeout=60000)
    time.sleep(5)

    if "/login" in page.url:
        print("ERROR: Pinterest redirigió al login. Vuelve a exportar PINTEREST_COOKIES.")
        sys.exit(1)

    input_file = page.locator('input[type="file"]').first
    input_file.wait_for(state="attached", timeout=30000)
    input_file.set_input_files(item["archivo"])
    time.sleep(6)

    try:
        campo_titulo = page.locator(
            'input[id*="storyboard-selector-title"], input[placeholder*="título" i], input[placeholder*="title" i]'
        ).first
        campo_titulo.wait_for(state="visible", timeout=45000)
        campo_titulo.fill(item["titulo"])
    except PlaywrightTimeoutError:
        pass

    try:
        campo_desc = page.locator('div[role="textbox"], div[contenteditable="true"]').first
        if campo_desc.is_visible(timeout=5000):
            campo_desc.click()
            page.keyboard.insert_text(item["descripcion"])
    except Exception:
        pass

    try:
        campo_enlace = page.locator(
            'input[id*="WebsiteField"], input[placeholder*="enlace" i], input[placeholder*="link" i], input[type="url"]'
        ).first
        if campo_enlace.is_visible(timeout=5000):
            campo_enlace.fill(item["enlace"])
    except Exception:
        pass

    seleccionar_tablero(page, item["tablero"])

    boton_publicar = None
    limite = time.time() + 60
    while time.time() < limite:
        candidato = buscar_elemento_visible(
            page,
            [
                'div[data-test-id="storyboard-creation-nav-done"] button',
                'button[data-test-id="storyboard-creation-nav-done"]',
                'button:has-text("Publicar")',
                'button:has-text("Publish")',
            ],
        )
        if candidato and candidato.is_enabled():
            boton_publicar = candidato
            break
        time.sleep(2)

    if not boton_publicar:
        print(f"ERROR: El botón Publicar no estuvo disponible para {os.path.basename(item['archivo'])}.")
        sys.exit(1)

    boton_publicar.click()
    print(f"      Pin {num}/{total} publicado: {item['titulo']}")
    time.sleep(12)


def main():
    raw_cookies = os.getenv("PINTEREST_COOKIES", "").strip()
    if not raw_cookies:
        print("ERROR: Falta PINTEREST_COOKIES.")
        sys.exit(1)

    cookies = normalizar_cookies(raw_cookies)
    cola = obtener_cola_pines("metadatos_redes.json")
    if not cola:
        print("ERROR: No hay pines disponibles para publicar.")
        sys.exit(1)

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox", "--disable-dev-shm-usage"],
        )
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36",
            viewport={"width": 1366, "height": 900},
            locale="es-ES",
        )
        context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined});")
        context.add_cookies(cookies)
        page = context.new_page()

        for idx, item in enumerate(cola, start=1):
            publicar_un_pin(page, item, idx, len(cola))

        browser.close()

    print("ÉXITO: Pines enviados a Pinterest correctamente.")


if __name__ == "__main__":
    main()
