import datetime
import getpass
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID


def main():
    print("=== Generador de Certificado Digital PKCS#12 (.p12) ===\n")

    nombre = input("Nombre completo [David Moisés Lagos Riaño]: ").strip() or "David Moisés Lagos Riaño"
    organizacion = input("Organización / Cargo [Abogado Especialista]: ").strip() or "Abogado Especialista"
    pais = (input("Código de país ISO (2 letras) [CO]: ").strip() or "CO").upper()[:2]
    archivo_salida = input("Nombre del archivo de salida [mi_firma_limpia.p12]: ").strip() or "mi_firma_limpia.p12"
    if not archivo_salida.lower().endswith((".p12", ".pfx")):
        archivo_salida += ".p12"

    try:
        anios = int(input("Años de validez [5]: ").strip() or "5")
    except ValueError:
        anios = 5

    while True:
        pwd1 = getpass.getpass("Ingresa la contraseña para proteger el certificado: ")
        if not pwd1:
            print("❌ La contraseña no puede estar vacía.")
            continue
        pwd2 = getpass.getpass("Confirma la contraseña: ")
        if pwd1 != pwd2:
            print("❌ Las contraseñas no coinciden. Intenta de nuevo.\n")
        else:
            break

    contrasena_bytes = pwd1.encode("utf-8")

    print("\n1. Generando clave privada segura (RSA 2048)...")
    private_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
    )

    print("2. Configurando datos del certificado...")
    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, nombre),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, organizacion),
        x509.NameAttribute(NameOID.COUNTRY_NAME, pais),
    ])

    ahora_utc = datetime.datetime.now(datetime.timezone.utc)

    print(f"3. Firmando certificado (Validez: {anios} años)...")
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(ahora_utc)
        .not_valid_after(ahora_utc + datetime.timedelta(days=365 * anios))
        .sign(private_key, hashes.SHA256())
    )

    print("4. Empaquetando y cifrando archivo .p12...")
    p12_bytes = serialization.serialize_key_and_certificates(
        nombre.encode("utf-8"),
        private_key,
        cert,
        None,
        serialization.BestAvailableEncryption(contrasena_bytes),
    )

    with open(archivo_salida, "wb") as f:
        f.write(p12_bytes)

    print("\n" + "=" * 52)
    print(f"✅ Certificado generado con éxito: {archivo_salida}")
    print("🔒 Guarda tu contraseña en un lugar seguro; no se almacena en el código.")
    print("=" * 52 + "\n")


if __name__ == "__main__":
    main()
