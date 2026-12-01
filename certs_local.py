"""Certificados HTTPS locales de Keko (corre con el Python de voz/.venv, que trae `cryptography`).

Crea una autoridad certificadora PROPIA (certs/ca.*) limitada por construccion a localhost, nombres .local y redes
privadas (10.x, 172.16-31.x, 192.168.x): aunque su clave se filtrara, no sirve para suplantar ningun sitio de internet.
Con ella firma el certificado del servidor (certs/leaf.*), que se regenera solo cuando cambian las IP del PC.
Nada de esto sale de tu PC. El navegador del celular solo necesita confiar UNA vez en certs/ca (se descarga en /keko-ca.crt).

  python certs_local.py --dir certs --ips <IP-de-tu-PC> --host <nombre-de-tu-PC>
"""
import argparse
import datetime as dt
import ipaddress
import json
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

PRIVADAS = ["127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16"]


def _guardar_clave(ruta: Path, clave) -> None:
    ruta.write_bytes(clave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))


def _crear_ca(carpeta: Path, host: str):
    clave = ec.generate_private_key(ec.SECP256R1())
    nombre = x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Keko"), x509.NameAttribute(NameOID.COMMON_NAME, f"Keko Local CA ({host})")])
    ahora = dt.datetime.now(dt.timezone.utc)
    permitidos = [x509.DNSName("localhost"), x509.DNSName("local"), x509.DNSName(host.lower())]  # RFC 5280: sin punto inicial ("local" ya cubre x.local)
    permitidos += [x509.IPAddress(ipaddress.ip_network(n)) for n in PRIVADAS] + [x509.IPAddress(ipaddress.ip_network("::1/128"))]
    cert = (x509.CertificateBuilder().subject_name(nombre).issuer_name(nombre).public_key(clave.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(ahora - dt.timedelta(days=1)).not_valid_after(ahora + dt.timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False, data_encipherment=False,
                                         key_agreement=False, key_cert_sign=True, crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.NameConstraints(permitted_subtrees=permitidos, excluded_subtrees=None), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(clave.public_key()), critical=False)
            .sign(clave, hashes.SHA256()))
    _guardar_clave(carpeta / "ca.key", clave)
    (carpeta / "ca.crt").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (carpeta / "ca.der").write_bytes(cert.public_bytes(serialization.Encoding.DER))  # esta es la que baja el celular
    return clave, cert


def _cargar_ca(carpeta: Path):
    clave = serialization.load_pem_private_key((carpeta / "ca.key").read_bytes(), password=None)
    cert = x509.load_pem_x509_certificate((carpeta / "ca.crt").read_bytes())
    return clave, cert


def _sans(ips, host):
    s = [x509.DNSName("localhost"), x509.DNSName(host.lower()), x509.DNSName("keko.local")]
    s += [x509.IPAddress(ipaddress.ip_address("127.0.0.1")), x509.IPAddress(ipaddress.ip_address("::1"))]
    s += [x509.IPAddress(ipaddress.ip_address(i)) for i in sorted(set(ips)) if i not in ("127.0.0.1", "::1")]
    return s


def _hoja_vigente(carpeta: Path, ips, host) -> bool:
    try:
        cert = x509.load_pem_x509_certificate((carpeta / "leaf.crt").read_bytes())
        ca = x509.load_pem_x509_certificate((carpeta / "ca.crt").read_bytes())
        actuales = set(cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.IPAddress))
        pedidas = {ipaddress.ip_address(i) for i in ips}
        queda = cert.not_valid_after_utc - dt.datetime.now(dt.timezone.utc)
        return pedidas <= actuales and queda > dt.timedelta(days=30) and cert.issuer == ca.subject
    except Exception:
        return False


def asegurar(carpeta: Path, ips, host: str) -> dict:
    carpeta.mkdir(parents=True, exist_ok=True)
    resultado = {"ca_creada": False, "hoja_creada": False}
    if not ((carpeta / "ca.key").exists() and (carpeta / "ca.crt").exists()):
        _crear_ca(carpeta, host)
        resultado["ca_creada"] = True
    if resultado["ca_creada"] or not _hoja_vigente(carpeta, ips, host):
        cak, cac = _cargar_ca(carpeta)
        clave = ec.generate_private_key(ec.SECP256R1())
        ahora = dt.datetime.now(dt.timezone.utc)
        # Se mantienen las IP que ya tenia el certificado anterior: al cambiar de red no se invalida lo que ya funcionaba.
        previas = []
        try:
            viejo = x509.load_pem_x509_certificate((carpeta / "leaf.crt").read_bytes())
            previas = [str(i) for i in viejo.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(x509.IPAddress)]
        except Exception:
            pass
        todas = list(dict.fromkeys(list(ips) + previas))[:8]
        cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "keko.local")]))
                .issuer_name(cac.subject).public_key(clave.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(ahora - dt.timedelta(days=1)).not_valid_after(ahora + dt.timedelta(days=365))
                .add_extension(x509.SubjectAlternativeName(_sans(todas, host)), critical=False)
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False, data_encipherment=False,
                                             key_agreement=False, key_cert_sign=False, crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(cac.public_key()), critical=False)
                .sign(cak, hashes.SHA256()))
        _guardar_clave(carpeta / "leaf.key", clave)
        (carpeta / "leaf.crt").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        resultado["hoja_creada"] = True
        resultado["ips"] = todas
    return resultado


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="certs")
    ap.add_argument("--ips", default="")
    ap.add_argument("--host", default="keko")
    a = ap.parse_args()
    r = asegurar(Path(a.dir), [i for i in a.ips.split(",") if i], a.host)
    print(json.dumps(r))
