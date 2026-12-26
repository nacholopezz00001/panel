"""Recoge los datos de todas las cuentas y escribe datos.json (lo último) e historico.json (evolución).

    python recolectar.py

- Instagram: lee el estadisticas.json que cada repo de publicación genera cada hora (sin tokens aquí).
- YouTube: datos públicos (feed RSS de los últimos vídeos + suscriptores de la página del canal) y, si existe el
  secreto YT_OAUTH, YouTube Analytics: horas vistas, retención y datos de cada vídeo (con 2-3 días de retraso).
- TikTok: datos públicos del perfil (seguidores, me gusta, vídeos).
Solo usa la biblioteca estándar de Python. Si una fuente falla, se apunta un aviso y se sigue.
"""
import datetime as dt
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")
AHORA = dt.datetime.now(dt.timezone.utc)
MAX_HISTORICO = 24 * 180     # una muestra por hora, unos 6 meses


def bajar(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "es-ES,es;q=0.9",
                                               "Cookie": "SOCS=CAI"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read().decode("utf-8", errors="replace")


def fecha(texto):
    """Convierte las fechas de las APIs (con o sin dos puntos en la zona horaria) a datetime UTC."""
    texto = re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", texto.replace("Z", "+00:00"))
    return dt.datetime.fromisoformat(texto).astimezone(dt.timezone.utc)


def numero(texto):
    """«1,2 mil» → 1200, «3,4 M» → 3400000, «15» → 15, «Sin» → 0."""
    t = texto.strip().lower().replace("\xa0", " ")
    if t.startswith("sin") or t.startswith("no "):
        return 0
    m = re.match(r"([\d.,]+)\s*(mil|k|m|mill|b)?", t)
    if not m:
        return None
    cifra, mult = m.group(1), m.group(2)
    if mult:
        valor = float(cifra.replace(".", "").replace(",", ".")) if "," in cifra else float(cifra)
        return int(round(valor * {"mil": 1e3, "k": 1e3, "m": 1e6, "mill": 1e6, "b": 1e9}[mult]))
    return int(cifra.replace(".", "").replace(",", ""))


# ---------- Instagram ----------
def instagram(cfg, avisos, nombre):
    url = f"https://raw.githubusercontent.com/{cfg['repo']}/main/estadisticas.json"
    try:
        d = json.loads(bajar(url))
    except Exception as e:
        avisos.append({"nivel": "serio", "cuenta": nombre, "texto": f"Instagram: no se pudo leer {url} ({e})"})
        return None
    perfil = d.get("perfil") or {}
    if perfil.get("username") and perfil["username"] != cfg["usuario"]:
        avisos.append({"nivel": "critico", "cuenta": nombre,
                       "texto": f"Instagram: las estadísticas son de @{perfil['username']}, no de @{cfg['usuario']}."})
    for clave in ("error_perfil", "error_medias"):
        if d.get(clave):
            avisos.append({"nivel": "serio", "cuenta": nombre, "texto": f"Instagram: {d[clave]}"})
    generado = dt.datetime.strptime(d["generado"], "%Y-%m-%d %H:%M UTC").replace(tzinfo=dt.timezone.utc)
    horas = (AHORA - generado).total_seconds() / 3600
    if horas > 26:
        avisos.append({"nivel": "aviso", "cuenta": nombre,
                       "texto": f"Instagram: las estadísticas tienen {int(horas)} h. ¿Se ha parado el repo?"})
    pubs = []
    for p in d.get("publicaciones", []):
        media = p.get("ig_reels_avg_watch_time")
        pubs.append({"plataforma": "instagram", "fecha": fecha(p["fecha"]).isoformat(), "titulo": p.get("texto", ""),
                     "enlace": p.get("enlace"), "tipo": p.get("tipo"), "visitas": p.get("views"),
                     "alcance": p.get("reach"), "me_gusta": p.get("likes", p.get("me_gusta")),
                     "comentarios": p.get("comments", p.get("comentarios")), "compartidos": p.get("shares"),
                     "guardados": p.get("saved"),
                     "visionado_medio_s": round(media / 1000, 1) if isinstance(media, (int, float)) else None})
    reels = [p for p in pubs if p["tipo"] == "reel" and p["visionado_medio_s"] is not None][:10]
    hace7 = AHORA - dt.timedelta(days=7)
    ultimos7 = [p for p in pubs if fecha(p["fecha"]) >= hace7]
    resumen = {
        "usuario": perfil.get("username") or cfg["usuario"],
        "enlace": f"https://www.instagram.com/{cfg['usuario']}/",
        "seguidores": perfil.get("followers_count"),
        "publicaciones": perfil.get("media_count"),
        "visitas_total": sum(p["visitas"] or 0 for p in pubs),
        "visitas_7d": sum(p["visitas"] or 0 for p in ultimos7),
        "publicados_7d": len(ultimos7),
        "compartidos_7d": sum(p["compartidos"] or 0 for p in ultimos7),
        "visionado_medio_s": round(sum(p["visionado_medio_s"] for p in reels) / len(reels), 1) if reels else None,
        "actualizado": generado.isoformat(),
    }
    if resumen["visionado_medio_s"] is not None and len(reels) >= 3 and resumen["visionado_medio_s"] < 5:
        avisos.append({"nivel": "aviso", "cuenta": nombre,
                       "texto": f"Instagram: visionado medio de {resumen['visionado_medio_s']} s en los últimos reels. "
                                "El gancho no retiene."})
    return {"resumen": resumen, "publicaciones": pubs}


# ---------- YouTube ----------
NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015",
      "m": "http://search.yahoo.com/mrss/"}


def youtube(cfg, avisos, nombre):
    canal = cfg["canal"]
    pubs, suscriptores = [], None
    try:
        raiz = ET.fromstring(bajar(f"https://www.youtube.com/feeds/videos.xml?channel_id={canal}"))
        for e in raiz.findall("a:entry", NS):
            enlace = e.find("a:link", NS).get("href")
            stats = e.find("m:group/m:community/m:statistics", NS)
            nota = e.find("m:group/m:community/m:starRating", NS)
            pubs.append({"plataforma": "youtube", "fecha": fecha(e.find("a:published", NS).text).isoformat(),
                         "titulo": e.find("a:title", NS).text, "enlace": enlace,
                         "tipo": "short" if "/shorts/" in enlace else "vídeo",
                         "visitas": int(stats.get("views")) if stats is not None else None,
                         "me_gusta": int(nota.get("count")) if nota is not None else None})
    except Exception as e:
        avisos.append({"nivel": "serio", "cuenta": nombre, "texto": f"YouTube: no se pudo leer el feed ({e})"})
    try:
        html = bajar(f"https://www.youtube.com/channel/{canal}?hl=es&gl=ES")
        m = (re.search(r'"accessibilityLabel":"([^"]*?) suscriptor', html)
             or re.search(r'"([^"]{1,20}?) suscriptores"', html)
             or re.search(r'"([^"]{1,20}?) subscribers?"', html))
        if m:
            suscriptores = numero(m.group(1))
        elif '"metadataParts"' in html:   # cabecera cargada pero sin cifra: YouTube la oculta cuando hay 0
            suscriptores = 0
    except Exception as e:
        avisos.append({"nivel": "serio", "cuenta": nombre, "texto": f"YouTube: no se pudo leer el canal ({e})"})
    if suscriptores is None:
        avisos.append({"nivel": "aviso", "cuenta": nombre, "texto": "YouTube: no se encontró el número de suscriptores."})
    hace7 = AHORA - dt.timedelta(days=7)
    ultimos7 = [p for p in pubs if fecha(p["fecha"]) >= hace7]
    resumen = {
        "usuario": cfg.get("usuario"),
        "enlace": f"https://www.youtube.com/channel/{canal}",
        "studio": f"https://studio.youtube.com/channel/{canal}",
        "suscriptores": suscriptores,
        "visitas_recientes": sum(p["visitas"] or 0 for p in pubs),
        "videos_recientes": len(pubs),
        "visitas_7d": sum(p["visitas"] or 0 for p in ultimos7),
        "publicados_7d": len(ultimos7),
        "largos": len([p for p in pubs if p["tipo"] == "vídeo"]),
    }
    return {"resumen": resumen, "publicaciones": pubs}


# ---------- YouTube Analytics (necesita el secreto YT_OAUTH) ----------
def token_acceso(oauth, clave):
    datos = urllib.parse.urlencode({"client_id": oauth["client_id"], "client_secret": oauth["client_secret"],
                                    "refresh_token": oauth["tokens"][clave], "grant_type": "refresh_token"}).encode()
    with urllib.request.urlopen(urllib.request.Request("https://oauth2.googleapis.com/token", data=datos), timeout=30) as r:
        return json.loads(r.read())["access_token"]


def informe(token, **params):
    url = "https://youtubeanalytics.googleapis.com/v2/reports?" + urllib.parse.urlencode({"ids": "channel==MINE", **params})
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            d = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(e.read().decode(errors="replace")[:200]) from None
    cols = [c["name"] for c in d.get("columnHeaders", [])]
    return [dict(zip(cols, fila)) for fila in d.get("rows", [])]


def tipo_contenido(fila):
    """La API puede devolver «videoOnDemand» o «VIDEO_ON_DEMAND»: se comparan sin mayúsculas ni guiones."""
    return fila["creatorContentType"].replace("_", "").lower()


def youtube_analytics(clave, yt, avisos, nombre):
    """Añade a yt['resumen'] horas vistas, retención y suscriptores ganados, y a cada vídeo su retención."""
    crudo = (os.environ.get("YT_OAUTH") or "").lstrip("\ufeff").strip()
    if not crudo:
        return
    try:
        oauth = json.loads(crudo)
    except json.JSONDecodeError:
        avisos.append({"nivel": "serio", "cuenta": nombre, "texto": "YouTube Analytics: el secreto YT_OAUTH no es un JSON válido."})
        return
    if clave not in oauth.get("tokens", {}):
        return
    hoy = AHORA.date()
    desde = lambda dias: (hoy - dt.timedelta(days=dias)).isoformat()
    r = yt["resumen"]
    try:
        token = token_acceso(oauth, clave)
        tot = informe(token, startDate=desde(28), endDate=hoy.isoformat(),
                      metrics="views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,"
                              "subscribersGained,subscribersLost")
        t = tot[0] if tot else {}
        r["a28"] = {"visitas": t.get("views"), "horas": round((t.get("estimatedMinutesWatched") or 0) / 60, 1),
                    "duracion_media_s": t.get("averageViewDuration"),
                    "porcentaje_visto": round(t["averageViewPercentage"], 1) if t.get("averageViewPercentage") else None,
                    "sus_ganados": t.get("subscribersGained"), "sus_perdidos": t.get("subscribersLost")}
        # Requisitos del Programa de Partners: horas de vídeo largo en 365 días y visitas de Shorts en 90 días.
        try:
            por_tipo = informe(token, startDate=desde(365), endDate=hoy.isoformat(), dimensions="creatorContentType",
                               metrics="views,estimatedMinutesWatched")
            largo = sum(f["estimatedMinutesWatched"] for f in por_tipo if tipo_contenido(f) == "videoondemand")
            r["horas_largos_365"] = round(largo / 60, 1)
            shorts90 = informe(token, startDate=desde(90), endDate=hoy.isoformat(), dimensions="creatorContentType",
                               metrics="views")
            r["visitas_shorts_90"] = sum(f["views"] for f in shorts90 if tipo_contenido(f) == "shorts")
        except RuntimeError as e:
            avisos.append({"nivel": "aviso", "cuenta": nombre, "texto": f"YouTube Analytics (por tipo): {e}"})
        videos = informe(token, startDate="2020-01-01", endDate=hoy.isoformat(), dimensions="video",
                         metrics="views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage",
                         sort="-views", maxResults=200)
        por_id = {v["video"]: v for v in videos}
        for p in yt["publicaciones"]:
            v = por_id.get(p["enlace"].rsplit("/", 1)[-1].split("=")[-1])
            if v:
                p["visionado_medio_s"] = v["averageViewDuration"]
                p["porcentaje_visto"] = round(v["averageViewPercentage"], 1)
                p["horas"] = round(v["estimatedMinutesWatched"] / 60, 1)
        r["analytics"] = True
    except Exception as e:
        avisos.append({"nivel": "serio", "cuenta": nombre, "texto": f"YouTube Analytics: {e}"})


# ---------- TikTok ----------
def tiktok(cfg, avisos, nombre):
    usuario = cfg["usuario"]
    try:
        html = bajar(f"https://www.tiktok.com/@{usuario}")
        m = re.search(r'"stats":\{"followerCount":(\d+),"followingCount":\d+,"heart":\d+,"heartCount":(\d+),'
                      r'"videoCount":(\d+)', html)
        if not m:
            raise ValueError("el perfil no trae datos (TikTok puede bloquear servidores)")
        seguidores, likes, videos = map(int, m.groups())
    except Exception as e:
        avisos.append({"nivel": "aviso", "cuenta": nombre, "texto": f"TikTok: {e}"})
        return None
    return {"resumen": {"usuario": usuario, "enlace": f"https://www.tiktok.com/@{usuario}",
                        "seguidores": seguidores, "me_gusta": likes, "videos": videos}, "publicaciones": []}


def main():
    config = json.load(open("config.json", encoding="utf-8"))
    avisos, cuentas = [], []
    for c in config["cuentas"]:
        n = c["nombre"]
        cuenta = {"id": c["id"], "nombre": n, "tema": c["tema"],
                  "instagram": instagram(c["ig"], avisos, n) if c.get("ig") else None,
                  "youtube": youtube(c["yt"], avisos, n) if c.get("yt") else None,
                  "tiktok": tiktok(c["tiktok"], avisos, n) if c.get("tiktok") else None}
        if cuenta["youtube"]:
            youtube_analytics(c["id"], cuenta["youtube"], avisos, n)
        if c.get("token_ig_caduca"):
            dias = (dt.date.fromisoformat(c["token_ig_caduca"]) - AHORA.date()).days
            if dias < 0:
                avisos.append({"nivel": "critico", "cuenta": n, "texto": "Instagram: el token ha caducado. Hay que renovarlo."})
            elif dias <= 21:
                avisos.append({"nivel": "aviso", "cuenta": n,
                               "texto": f"Instagram: el token caduca en {dias} días ({c['token_ig_caduca']})."})
        cuentas.append(cuenta)

    datos = {"generado": AHORA.isoformat(timespec="minutes"), "cuentas": cuentas, "avisos": avisos}
    with open("datos.json", "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=1)

    # Histórico: una muestra por hora con las cifras clave de cada cuenta.
    try:
        historico = json.load(open("historico.json", encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        historico = []
    muestra = {"t": AHORA.strftime("%Y-%m-%dT%H:00Z"), "c": {}}
    for c in cuentas:
        r = {}
        if c["instagram"]:
            r["ig_seg"] = c["instagram"]["resumen"]["seguidores"]
            r["ig_vis"] = c["instagram"]["resumen"]["visitas_total"]
        if c["youtube"]:
            r["yt_sus"] = c["youtube"]["resumen"]["suscriptores"]
            r["yt_vis"] = c["youtube"]["resumen"]["visitas_recientes"]
            if c["youtube"]["resumen"].get("horas_largos_365") is not None:
                r["yt_horas"] = c["youtube"]["resumen"]["horas_largos_365"]
        if c["tiktok"]:
            r["tt_seg"] = c["tiktok"]["resumen"]["seguidores"]
            r["tt_lik"] = c["tiktok"]["resumen"]["me_gusta"]
        muestra["c"][c["id"]] = r
    historico = [h for h in historico if h["t"] != muestra["t"]] + [muestra]
    with open("historico.json", "w", encoding="utf-8") as f:
        json.dump(historico[-MAX_HISTORICO:], f, ensure_ascii=False, separators=(",", ":"))

    print(f"{len(cuentas)} cuentas, {len(avisos)} avisos")
    for a in avisos:
        print(f"  [{a['nivel']}] {a['cuenta']}: {a['texto']}")


if __name__ == "__main__":
    main()
