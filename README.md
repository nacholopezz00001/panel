# Panel de cuentas

Panel con los datos de todas las cuentas (Instagram, YouTube y TikTok), publicado en GitHub Pages.

- `recolectar.py` junta los datos y escribe `datos.json` (lo último) e `historico.json` (una muestra por hora).
  - Instagram: lee el `estadisticas.json` de cada repo de publicación, que se genera cada hora.
  - YouTube y TikTok: datos públicos, sin claves.
- `.github/workflows/actualizar.yml` lo ejecuta cada hora.
- `index.html` es la página; se recarga sola cada 5 minutos.
- Las cuentas se configuran en `config.json`.
