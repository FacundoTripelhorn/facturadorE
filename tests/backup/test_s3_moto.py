"""S3 emulado con moto: put/get del seed, región, perfil y errores traducidos."""

from __future__ import annotations

from http import HTTPStatus

import boto3
import pytest
from moto import mock_aws

from facturador.backup.aws_credentials import (
    AWS_SHARED_CREDENTIALS_FILE,
    guardar_credenciales,
)
from facturador.backup.s3_seed import (
    CONEXION_BODY,
    Boto3ObjectStore,
    CodigoConexion,
    ErrorConexionS3,
    S3SeedAdapter,
    SeedLocation,
    clasificar_error_s3,
    crear_cliente_s3,
    probar_conexion,
)
from facturador.certificates.fiscal_identity import seal_fiscal_cuit
from facturador.constants import ArcaEnvironment
from facturador.storage import repo
from facturador.web.view_constants import Accion
from tests.conftest import TEST_CUIT, with_csrf

ACCESS = "AKIAIOSFODNN7EXAMPLE"
SECRET = "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
AGE_KEY = "age1ql3z7hjy54pw3hyww5ayyfg7zqgvc7w3j2elw8zmrj2kg5sfn9aqmcac8p"


def _location(bucket: str = "user-private-bucket") -> SeedLocation:
    return SeedLocation.from_config(
        bucket=bucket,
        prefix="facturador",
        cuit="20123456789",
        environment=ArcaEnvironment.HOMO,
    )


class _ErrorAWS(Exception):
    def __init__(self, codigo: str, status: int) -> None:
        super().__init__(codigo)
        self.response = {
            "Error": {"Code": codigo},
            "ResponseMetadata": {"HTTPStatusCode": status},
        }


def _error(codigo: str, status: int) -> _ErrorAWS:
    return _ErrorAWS(codigo, status)


@pytest.mark.parametrize(
    ("codigo", "status", "esperado"),
    [
        ("InvalidAccessKeyId", HTTPStatus.FORBIDDEN, CodigoConexion.CREDENCIALES),
        ("SignatureDoesNotMatch", HTTPStatus.FORBIDDEN, CodigoConexion.CREDENCIALES),
        ("AccessDenied", HTTPStatus.FORBIDDEN, CodigoConexion.DENEGADO),
        ("NoSuchBucket", HTTPStatus.NOT_FOUND, CodigoConexion.BUCKET),
        ("AuthorizationHeaderMalformed", HTTPStatus.BAD_REQUEST, CodigoConexion.REGION),
        ("PermanentRedirect", HTTPStatus.MOVED_PERMANENTLY, CodigoConexion.REGION),
        ("", HTTPStatus.MOVED_PERMANENTLY, CodigoConexion.REGION),
        (
            "IllegalLocationConstraintException",
            HTTPStatus.BAD_REQUEST,
            CodigoConexion.REGION,
        ),
        ("", HTTPStatus.FORBIDDEN, CodigoConexion.DENEGADO),
    ],
)
def test_clasifica_errores_de_aws(
    codigo: str, status: int, esperado: CodigoConexion
) -> None:
    assert clasificar_error_s3(_error(codigo, status)) == esperado
    assert SECRET not in ErrorConexionS3(esperado).mensaje


def test_clasifica_sin_conexion_y_sin_credenciales() -> None:
    assert clasificar_error_s3(ConnectionError("red")) is CodigoConexion.CONEXION
    assert clasificar_error_s3(TimeoutError()) is CodigoConexion.CONEXION

    class NoCredentialsError(Exception):
        pass

    class EndpointConnectionError(Exception):
        pass

    assert clasificar_error_s3(NoCredentialsError()) is CodigoConexion.CREDENCIALES
    assert clasificar_error_s3(EndpointConnectionError()) is CodigoConexion.CONEXION


@mock_aws
def test_put_get_seed_y_recipients_en_moto() -> None:
    boto3.client("s3", region_name="us-east-1").create_bucket(
        Bucket="user-private-bucket"
    )
    adapter = S3SeedAdapter(
        _location(),
        Boto3ObjectStore(region_name="us-east-1"),
        max_attempts=1,
        backoff_base_s=0,
    )
    adapter.put_seed(b"AGE-ENCRYPTED-v1")
    assert adapter.get_seed() == b"AGE-ENCRYPTED-v1"
    adapter.put_seed(b"AGE-ENCRYPTED-v2")
    assert adapter.get_seed() == b"AGE-ENCRYPTED-v2"
    adapter.put_recipients(f"# maquina\n{AGE_KEY}\n")
    texto = adapter.get_recipients()
    assert AGE_KEY in texto
    assert SECRET.encode() not in b"AGE-ENCRYPTED-v2"
    for cuerpo in _objetos("user-private-bucket", "us-east-1").values():
        assert SECRET.encode() not in cuerpo


@mock_aws
def test_la_region_del_cliente_es_la_del_bucket() -> None:
    boto3.client("s3", region_name="sa-east-1").create_bucket(
        Bucket="bucket-sur",
        CreateBucketConfiguration={"LocationConstraint": "sa-east-1"},
    )
    store = Boto3ObjectStore(region_name="sa-east-1")
    store.put("bucket-sur", "facturador/20123456789/homo/seed.age", b"cifrado")
    assert store.get("bucket-sur", "facturador/20123456789/homo/seed.age") == b"cifrado"


@mock_aws
def test_probar_desde_la_ui_muestra_ok(api) -> None:
    seal_fiscal_cuit(api.conn, TEST_CUIT)
    repo.save_settings(
        api.conn,
        {
            "backup_s3_bucket": "bucket-ui",
            "backup_s3_prefix": "facturador",
            "backup_s3_region": "us-east-1",
        },
    )
    boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="bucket-ui")
    respuesta = api.post(
        Accion.PROBAR_CONEXION_S3,
        data=with_csrf(api, {}),
        follow_redirects=False,
    )
    assert respuesta.status_code == 303
    assert respuesta.headers["location"].endswith("aviso=conexion")
    pagina = api.get(respuesta.headers["location"]).text
    assert "Conexión con S3 correcta." in pagina
    assert SECRET not in pagina


def test_perfil_de_entorno_inexistente_se_traduce(api, monkeypatch) -> None:
    seal_fiscal_cuit(api.conn, TEST_CUIT)
    repo.save_settings(
        api.conn,
        {
            "backup_s3_bucket": "bucket-ui",
            "backup_s3_prefix": "facturador",
            "backup_s3_region": "us-east-1",
        },
    )

    class ProfileNotFound(Exception):
        pass

    def explota(*_args: object, **_kwargs: object) -> object:
        raise ProfileNotFound("no such profile")

    monkeypatch.setattr(boto3, "client", explota)
    respuesta = api.post(
        Accion.PROBAR_CONEXION_S3,
        data=with_csrf(api, {}),
        follow_redirects=False,
    )
    assert respuesta.status_code == 303
    pagina = api.get(respuesta.headers["location"]).text
    assert "Credenciales inválidas" in pagina
    assert "ProfileNotFound" not in pagina


@mock_aws
def test_probar_bucket_inexistente_desde_la_ui(api) -> None:
    seal_fiscal_cuit(api.conn, TEST_CUIT)
    repo.save_settings(
        api.conn,
        {
            "backup_s3_bucket": "bucket-que-no-esta",
            "backup_s3_prefix": "facturador",
            "backup_s3_region": "us-east-1",
        },
    )
    respuesta = api.post(
        Accion.PROBAR_CONEXION_S3,
        data=with_csrf(api, {}),
        follow_redirects=False,
    )
    assert respuesta.status_code == 303
    pagina = api.get(respuesta.headers["location"]).text
    assert "El bucket no existe." in pagina
    assert "NoSuchBucket" not in pagina
    assert SECRET not in pagina


@mock_aws
def test_probar_conexion_escribe_lee_y_borra() -> None:
    boto3.client("s3", region_name="us-east-1").create_bucket(
        Bucket="user-private-bucket"
    )
    probar_conexion(_location(), region_name="us-east-1", profile_name=None)
    assert _objetos("user-private-bucket", "us-east-1") == {}


@mock_aws
def test_bucket_inexistente_se_traduce() -> None:
    with pytest.raises(ErrorConexionS3) as exc:
        probar_conexion(
            _location("no-existe"), region_name="us-east-1", profile_name=None
        )
    assert exc.value.codigo is CodigoConexion.BUCKET
    assert exc.value.mensaje == "El bucket no existe."
    assert SECRET not in exc.value.mensaje


def test_sin_permiso_de_borrado_la_prueba_igual_es_correcta() -> None:
    objetos: dict[tuple[str, str], bytes] = {}

    class Cliente:
        def put_object(self, *, Bucket: str, Key: str, Body: bytes) -> dict:
            objetos[(Bucket, Key)] = Body
            return {}

        def get_object(self, *, Bucket: str, Key: str) -> dict:
            cuerpo = objetos[(Bucket, Key)]

            class Body:
                def read(self) -> bytes:
                    return cuerpo

            return {"Body": Body()}

        def delete_object(self, *, Bucket: str, Key: str) -> dict:
            raise _error("AccessDenied", HTTPStatus.FORBIDDEN)

    probar_conexion(
        _location(),
        region_name="us-east-1",
        profile_name=None,
        client=Cliente(),
    )
    assert list(objetos.values()) == [CONEXION_BODY]


def test_el_perfil_pasa_region_y_claves_y_pisa_el_entorno(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "credentials"
    monkeypatch.setenv(AWS_SHARED_CREDENTIALS_FILE, str(path))
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIAENVIRONMENTSAMPLE")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "env-secret-should-not-be-used")
    guardar_credenciales(ACCESS, SECRET, path=path)
    capturado: dict[str, object] = {}

    def espiar(servicio: str, **kwargs: object) -> object:
        capturado["servicio"] = servicio
        capturado["kwargs"] = kwargs
        raise RuntimeError("stop")

    monkeypatch.setattr(boto3, "client", espiar)
    with pytest.raises(RuntimeError, match="stop"):
        crear_cliente_s3(region_name="sa-east-1", profile_name="facturadore")
    kwargs = capturado["kwargs"]
    assert isinstance(kwargs, dict)
    assert kwargs["region_name"] == "sa-east-1"
    assert kwargs["aws_access_key_id"] == ACCESS
    assert kwargs["aws_secret_access_key"] == SECRET
    assert "aws_session_token" not in kwargs
    assert kwargs["aws_access_key_id"] != "AKIAENVIRONMENTSAMPLE"


def test_el_perfil_pasa_el_token_de_sesion(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "credentials"
    token = "sesiondeprueba="
    monkeypatch.setenv(AWS_SHARED_CREDENTIALS_FILE, str(path))
    path.write_text(
        "[facturadore]\n"
        f"aws_access_key_id = {ACCESS}\n"
        f"aws_secret_access_key = {SECRET}\n"
        f"aws_session_token = {token}\n",
        encoding="utf-8",
    )
    capturado: dict[str, object] = {}

    def espiar(servicio: str, **kwargs: object) -> object:
        capturado["servicio"] = servicio
        capturado["kwargs"] = kwargs
        raise RuntimeError("stop")

    monkeypatch.setattr(boto3, "client", espiar)
    with pytest.raises(RuntimeError, match="stop"):
        crear_cliente_s3(region_name="sa-east-1", profile_name="facturadore")
    kwargs = capturado["kwargs"]
    assert isinstance(kwargs, dict)
    assert kwargs["region_name"] == "sa-east-1"
    assert kwargs["aws_access_key_id"] == ACCESS
    assert kwargs["aws_secret_access_key"] == SECRET
    assert kwargs["aws_session_token"] == token
    assert token not in str(capturado["servicio"])


def test_sin_perfil_el_cliente_usa_la_cadena(monkeypatch: pytest.MonkeyPatch) -> None:
    capturado: dict[str, object] = {}

    def espiar(servicio: str, **kwargs: object) -> object:
        capturado["kwargs"] = kwargs
        raise RuntimeError("stop")

    monkeypatch.setattr(boto3, "client", espiar)
    with pytest.raises(RuntimeError, match="stop"):
        crear_cliente_s3(region_name="sa-east-1", profile_name=None)
    kwargs = capturado["kwargs"]
    assert isinstance(kwargs, dict)
    assert kwargs == {"region_name": "sa-east-1"}


def _objetos(bucket: str, region: str) -> dict[str, bytes]:
    cliente = boto3.client("s3", region_name=region)
    listado = cliente.list_objects_v2(Bucket=bucket)
    salida: dict[str, bytes] = {}
    for item in listado.get("Contents", []):
        clave = item["Key"]
        cuerpo = cliente.get_object(Bucket=bucket, Key=clave)["Body"].read()
        salida[clave] = cuerpo
    return salida
