import hashlib

from translate_pdf.shared.config.database import open_connection


def save_sample_artwork(name: str, content: bytes, prompt: str) -> str:
    digest = hashlib.sha256(content).digest()
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            """INSERT INTO end2end_sample_artwork (sha256, name, content, prompt)
               VALUES (%s, %s, %s, %s) ON CONFLICT (sha256) DO NOTHING""",
            (digest, name, content, prompt),
        )
    return digest.hex()


def load_sample_artwork(sha256: str) -> bytes:
    digest = bytes.fromhex(sha256)
    with open_connection() as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT content FROM end2end_sample_artwork WHERE sha256 = %s", (digest,)
        )
        row = cursor.fetchone()
        if row is None:
            raise ValueError("Sample artwork is not available in PostgreSQL")
        content = bytes(row[0])
    if hashlib.sha256(content).digest() != digest:
        raise ValueError("Stored sample artwork failed its integrity check")
    return content
