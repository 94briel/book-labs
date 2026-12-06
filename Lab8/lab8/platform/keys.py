from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

KEYS = Path("/keys")
TEAMS = ["payments-2026", "platform-2026"]

for kid in TEAMS:
    if (KEYS / f"{kid}.pem").exists():
        continue
    key = ec.generate_private_key(ec.SECP256R1())
    (KEYS / f"{kid}.pem").write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                        serialization.NoEncryption()))
    (KEYS / f"{kid}.pub").write_bytes(key.public_key().public_bytes(serialization.Encoding.PEM,
                                                                    serialization.PublicFormat.SubjectPublicKeyInfo))
    print(f"[keys] created the {kid} key pair", flush=True)
