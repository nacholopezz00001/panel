"""Autoriza al panel a leer YouTube Analytics (solo lectura) de cada canal. Se ejecuta UNA vez, en tu ordenador.

    python autorizar_youtube.py            (o: python autorizar_youtube.py RUTA_DEL_JSON)

1. Lee el cliente OAuth (el archivo client_secret_*.json que descargas de Google Cloud) de la carpeta Descargas.
2. Para cada canal abre el navegador: eliges el canal y aceptas el permiso de solo lectura.
3. Junta todo en un JSON y lo copia al portapapeles. **No lo muestra en pantalla ni lo guarda en disco.**
4. Ese JSON se pega en GitHub como secreto YT_OAUTH del repo panel.
"""
import glob
import http.server
import json
import os
import secrets
import subprocess
import sys
import urllib.parse
import urllib.request
import webbrowser

CANALES = [("retoen5", "Reto en 5", "UCFdRMLE00DDzShHQR-4BqgQ"),
           ("parecementira", "Parece Mentira", "UC8Dx4HDwrrPEuQH2V8xfYpQ")]
SCOPES = "https://www.googleapis.com/auth/yt-analytics.readonly https://www.googleapis.com/auth/youtube.readonly"
PUERTO = 8899


def cliente():
    if len(sys.argv) > 1:   # ruta del archivo, si no está en Descargas
        archivos = [sys.argv[1]]
    else:
        casa = os.path.expanduser("~")
        archivos = sorted({f for d in ("Downloads", "Descargas", "Desktop", "Escritorio")
                           for f in glob.glob(os.path.join(casa, d, "client_secret_*.json"))}, key=os.path.getmtime)
    if not archivos:
        sys.exit("No encuentro ningún client_secret_*.json en Descargas. Pasa la ruta: python autorizar_youtube.py RUTA")
    datos = json.load(open(archivos[-1], encoding="utf-8"))
    datos = datos.get("installed") or datos.get("web")
    return archivos[-1], datos["client_id"], datos["client_secret"]


def pedir_codigo(client_id, nombre):
    estado = secrets.token_urlsafe(16)
    recibido = {}

    class Manejador(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if "code" not in q and "error" not in q:
                self.send_response(204); self.end_headers(); return
            recibido.update({k: v[0] for k, v in q.items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            texto = "Listo. Ya puedes cerrar esta pestaña y volver." if "code" in q else f"Error: {q.get('error')}"
            self.wfile.write(f"<h2 style='font-family:sans-serif'>{texto}</h2>".encode())

        def log_message(self, *a):
            pass

    servidor = http.server.HTTPServer(("127.0.0.1", PUERTO), Manejador)
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
        "client_id": client_id, "redirect_uri": f"http://127.0.0.1:{PUERTO}", "response_type": "code",
        "scope": SCOPES, "access_type": "offline", "prompt": "consent select_account", "state": estado})
    print(f"\n>>> Se abre el navegador. Elige el canal «{nombre}» y acepta.")
    print("    Si sale «Google no ha verificado esta aplicación»: Configuración avanzada → Ir a … (no seguro).")
    webbrowser.open(url)
    while "code" not in recibido and "error" not in recibido:
        servidor.handle_request()
    servidor.server_close()
    if recibido.get("state") != estado or "code" not in recibido:
        sys.exit(f"No se pudo autorizar: {recibido.get('error', 'respuesta rara')}")
    return recibido["code"]


def post(url, datos):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(datos).encode())
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def main():
    archivo, client_id, client_secret = cliente()
    print(f"Cliente OAuth: {os.path.basename(archivo)}")
    tokens = {}
    for clave, nombre, canal in CANALES:
        while True:
            codigo = pedir_codigo(client_id, nombre)
            t = post("https://oauth2.googleapis.com/token", {
                "code": codigo, "client_id": client_id, "client_secret": client_secret,
                "redirect_uri": f"http://127.0.0.1:{PUERTO}", "grant_type": "authorization_code"})
            req = urllib.request.Request("https://www.googleapis.com/youtube/v3/channels?part=snippet&mine=true",
                                         headers={"Authorization": f"Bearer {t['access_token']}"})
            with urllib.request.urlopen(req, timeout=30) as r:
                items = json.loads(r.read()).get("items", [])
            elegido = items[0]["id"] if items else None
            if elegido == canal and t.get("refresh_token"):
                tokens[clave] = t["refresh_token"]
                print(f"    OK: {nombre}")
                break
            print(f"    Ese no era «{nombre}» (has elegido {items[0]['snippet']['title'] if items else 'ninguno'}). "
                  "Otra vez.")
    secreto = json.dumps({"client_id": client_id, "client_secret": client_secret, "tokens": tokens})
    subprocess.run("clip", input=secreto.encode("utf-16-le"), check=True)
    print("\nHecho. El secreto está copiado en el portapapeles (no se muestra ni se guarda).")
    print("Pégalo en GitHub: repo panel → Settings → Secrets and variables → Actions → secreto YT_OAUTH.")


if __name__ == "__main__":
    main()
