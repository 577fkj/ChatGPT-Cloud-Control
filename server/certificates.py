from datetime import datetime, timedelta, timezone
from pathlib import Path
import secrets
import tempfile

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID


def ensure_certificates(directory: Path):
    directory.mkdir(parents=True, exist_ok=True)
    root_path = directory / "ca.crt"
    root_key_path = directory / "ca.key"
    if root_path.exists() != root_key_path.exists():
        raise RuntimeError("CA 证书与私钥不完整，请恢复缺失文件")
    now = datetime.now(timezone.utc)
    if root_path.exists():
        ca = x509.load_pem_x509_certificate(root_path.read_bytes())
        key = serialization.load_pem_private_key(root_key_path.read_bytes(), password=None)
        if ca.not_valid_after_utc <= now:
            raise RuntimeError("CA 已过期，请更换证书目录并重新安装新的 CA")
        if ca.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo) != key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo):
            raise RuntimeError("CA 证书与私钥不匹配")
    else:
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        identifier = secrets.token_bytes(20)
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "AB Local Configuration CA")])
        ca = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject).public_key(key.public_key())
              .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(minutes=5))
              .not_valid_after(now + timedelta(days=3650)).add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
              .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, None, None), critical=True)
              .add_extension(x509.SubjectKeyIdentifier(identifier), critical=False)
              .add_extension(x509.AuthorityKeyIdentifier(identifier, None, None), critical=False)
              .sign(key, algorithm=hashes.SHA256()))
        root_key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        root_path.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    leaf_path, leaf_key_path = directory / "ab.chatgpt.com.crt", directory / "ab.chatgpt.com.key"
    renew = not leaf_path.exists() or not leaf_key_path.exists()
    if not renew:
        leaf = x509.load_pem_x509_certificate(leaf_path.read_bytes())
        renew = leaf.not_valid_after_utc < now + timedelta(days=7)
    if renew:
        leaf_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        leaf = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "ab.chatgpt.com")]))
                .issuer_name(ca.subject).public_key(leaf_key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(minutes=5)).not_valid_after(min(now + timedelta(days=365), ca.not_valid_after_utc))
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .add_extension(x509.SubjectAlternativeName([x509.DNSName("ab.chatgpt.com")]), critical=False)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                .add_extension(x509.KeyUsage(True, False, True, False, False, False, False, None, None), critical=True)
                .add_extension(x509.SubjectKeyIdentifier(secrets.token_bytes(20)), critical=False)
                .add_extension(x509.AuthorityKeyIdentifier(ca.extensions.get_extension_for_class(x509.SubjectKeyIdentifier).value.digest, None, None), critical=False)
                .sign(key, algorithm=hashes.SHA256()))
        leaf_key_path.write_bytes(leaf_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        leaf_path.write_bytes(leaf.public_bytes(serialization.Encoding.PEM) + ca.public_bytes(serialization.Encoding.PEM))
    return {"ca": root_path, "cert": leaf_path, "key": leaf_key_path,
            "expires": x509.load_pem_x509_certificate(leaf_path.read_bytes()).not_valid_after_utc.isoformat(),
            "caExpires": ca.not_valid_after_utc.isoformat()}


def regenerate_certificates(directory: Path, context=None):
    directory = directory.resolve()
    filenames = ("ca.key", "ab.chatgpt.com.key", "ab.chatgpt.com.crt", "ca.crt")
    previous = {name: (directory / name).read_bytes() for name in filenames}
    with tempfile.TemporaryDirectory(prefix=".ca-", dir=directory.parent) as temporary:
        staged = Path(temporary)
        ensure_certificates(staged)
        try:
            for name in filenames:
                (staged / name).replace(directory / name)
            if context is not None:
                context.load_cert_chain(str(directory / "ab.chatgpt.com.crt"), str(directory / "ab.chatgpt.com.key"))
            return ensure_certificates(directory)
        except Exception:
            for name, content in previous.items():
                restore = staged / ("restore-" + name)
                restore.write_bytes(content)
                restore.replace(directory / name)
            if context is not None:
                context.load_cert_chain(str(directory / "ab.chatgpt.com.crt"), str(directory / "ab.chatgpt.com.key"))
            raise


def tls_context_factory(app):
    def factory(config, create_context):
        context = create_context()
        app.state.tls_context = context
        return context
    return factory
