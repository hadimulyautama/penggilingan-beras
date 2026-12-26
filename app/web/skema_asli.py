"""Kembalikan skema https yang hilang di proxy Railway.

TLS diakhiri di proxy Railway; sambungan ke kontainer berupa http biasa.
Uvicorn hanya mempercayai `X-Forwarded-Proto` dari 127.0.0.1, jadi aplikasi
melihat `http`: kuki sesi terkirim tanpa `Secure`, dan pengalihan garis miring
menunjuk ke alamat http.

HANYA skemanya yang dibaca. Alamat pengunjung (`X-Forwarded-For`) sengaja tidak
disentuh: ia kunci pembatas percobaan masuk, dan mempercayainya mentah-mentah
memberi penebak sandi cara berganti alamat sesuka hati.

Di luar Railway headernya diabaikan, sehingga http di localhost tetap bisa
masuk. Panggilan antarlayanan lewat jaringan dalam tidak membawa header ini
dan tetap terbaca http.
"""
import os


class SkemaAsli:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket") and os.environ.get("RAILWAY_ENVIRONMENT_ID"):
            # Nilai paling kanan ditulis proxy terdekat, yaitu Railway sendiri.
            proto = b",".join(v for k, v in scope["headers"] if k == b"x-forwarded-proto")
            if proto.rpartition(b",")[2].strip().lower() == b"https":
                scope = {**scope, "scheme": "wss" if scope["type"] == "websocket" else "https"}
        await self.app(scope, receive, send)
