"""Client workspaces: brand profiles and assets under `clients/<id>/`.

Every path is built from a validated client ID, asset kind and file name and
checked to stay inside the client's own folder, so one client's files can never
be read or written through another's.
"""

import os
import re
import tempfile
import unicodedata
from pathlib import Path
from typing import Annotated, BinaryIO

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

CLIENTS_DIR = Path(__file__).resolve().parents[2] / "clients"
PROFILE_FILE = "client.yaml"
BRAND_FILE = "brand.md"
ASSETS_DIR = "assets"
CLIENT_ID_PATTERN = r"^[a-z0-9][a-z0-9-]{0,39}$"
MAX_BRAND_LENGTH = 20_000
MAX_ASSET_BYTES = 200 * 1024 * 1024
COPY_CHUNK_BYTES = 1024 * 1024
# Each asset kind accepts only these extensions, compared in lowercase.
ASSET_KINDS: dict[str, frozenset[str]] = {
    "logos": frozenset({".png", ".svg", ".jpg", ".jpeg", ".webp"}),
    "fonts": frozenset({".ttf", ".otf", ".woff", ".woff2"}),
    "photos": frozenset({".jpg", ".jpeg", ".png", ".webp"}),
    "videos": frozenset({".mp4", ".mov", ".webm"}),
    "audio": frozenset({".mp3", ".wav", ".m4a", ".flac"}),
}
ASSET_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*(\.[A-Za-z0-9_-]+)*$")
MAX_ASSET_NAME_LENGTH = 100

ClientId = Annotated[str, StringConstraints(pattern=CLIENT_ID_PATTERN)]
HexColor = Annotated[str, StringConstraints(pattern=r"^#[0-9A-Fa-f]{6}$")]
Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]
# A slogan has to fit on one line of the reel.
Slogan = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)
]
TextList = Annotated[list[Text], Field(max_length=30)]


class BrandColors(BaseModel):
    model_config = ConfigDict(extra="forbid")

    background: HexColor
    surface: HexColor
    primary: HexColor
    accent: HexColor
    text: HexColor
    muted: HexColor


class SocialAccount(BaseModel):
    model_config = ConfigDict(extra="forbid")

    network: Text
    handle: Text


def _comparable(text: str) -> str:
    """Fold case, accents and punctuation so near-identical slogans match."""
    folded = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in folded if char.isalnum())


class ClientProfile(BaseModel):
    """The structured part of a client, stored in `client.yaml`."""

    model_config = ConfigDict(extra="forbid")

    id: ClientId
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
    ]
    activity: TextList = []
    colors: BrandColors
    fonts: TextList = []
    audience: TextList = []
    tone: TextList = []
    slogans: Annotated[list[Slogan], Field(min_length=1, max_length=10)]
    forbidden_slogans: TextList = []
    restrictions: TextList = []
    social: Annotated[list[SocialAccount], Field(max_length=20)] = []

    @model_validator(mode="after")
    def no_forbidden_slogan(self) -> "ClientProfile":
        forbidden = {_comparable(slogan) for slogan in self.forbidden_slogans}
        for slogan in self.slogans:
            if _comparable(slogan) in forbidden:
                raise ValueError(f"The slogan '{slogan}' is forbidden.")
        return self


class Client(ClientProfile):
    """A client profile with its brand context for agents, from `brand.md`."""

    brand: Annotated[str, StringConstraints(max_length=MAX_BRAND_LENGTH)] = ""


class ClientSummary(BaseModel):
    id: str
    name: str


class ClientIssue(BaseModel):
    client: str
    message: str


class ClientList(BaseModel):
    clients: list[ClientSummary]
    issues: list[ClientIssue]


class Asset(BaseModel):
    kind: str
    name: str
    size: int


class ClientNotFound(LookupError):
    pass


class ClientExists(FileExistsError):
    pass


class ClientFileError(ValueError):
    pass


class AssetRejected(ValueError):
    pass


class AssetExists(FileExistsError):
    pass


class AssetTooLarge(ValueError):
    pass


def _client_dir(client_id: str) -> Path:
    """Return the client's folder, refusing IDs that could leave CLIENTS_DIR."""
    if not re.fullmatch(CLIENT_ID_PATTERN, client_id):
        raise ClientNotFound(client_id)
    root = CLIENTS_DIR.resolve()
    folder = root / client_id
    if folder.is_symlink() or folder.resolve().parent != root:
        raise ClientNotFound(client_id)
    return folder


def _existing_client_dir(client_id: str) -> Path:
    folder = _client_dir(client_id)
    if not (folder / PROFILE_FILE).is_file():
        raise ClientNotFound(client_id)
    return folder


def _read_client(folder: Path) -> Client:
    profile_path = folder / PROFILE_FILE
    if profile_path.is_symlink():
        raise ClientFileError(f"{PROFILE_FILE}: must not be a symbolic link.")
    try:
        data = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
        brand_path = folder / BRAND_FILE
        brand = (
            brand_path.read_text(encoding="utf-8")
            if brand_path.is_file() and not brand_path.is_symlink()
            else ""
        )
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise ClientFileError(f"{PROFILE_FILE}: could not read the profile.") from exc
    if not isinstance(data, dict):
        raise ClientFileError(f"{PROFILE_FILE}: the profile must be a mapping.")
    try:
        client = Client.model_validate({**data, "brand": brand})
    except ValidationError as exc:
        fields = ", ".join(
            ".".join(str(part) for part in error["loc"]) or "profile"
            for error in exc.errors()
        )
        raise ClientFileError(f"{PROFILE_FILE}: invalid fields: {fields}.") from exc
    if client.id != folder.name:
        raise ClientFileError(f"{PROFILE_FILE}: id must match the folder.")
    return client


def list_clients() -> ClientList:
    clients: list[ClientSummary] = []
    issues: list[ClientIssue] = []
    root = CLIENTS_DIR
    folders = sorted(root.iterdir()) if root.is_dir() else []
    for folder in folders:
        if not re.fullmatch(CLIENT_ID_PATTERN, folder.name):
            continue
        try:
            client = _read_client(_existing_client_dir(folder.name))
        except ClientNotFound:
            continue
        except ClientFileError as error:
            issues.append(ClientIssue(client=folder.name, message=str(error)))
            continue
        clients.append(ClientSummary(id=client.id, name=client.name))
    return ClientList(clients=clients, issues=issues)


def get_client(client_id: str) -> Client:
    """Return a valid client; an invalid or unsafe one counts as not found."""
    try:
        return _read_client(_existing_client_dir(client_id))
    except ClientFileError as exc:
        raise ClientNotFound(client_id) from exc


def _write_atomic(path: Path, text: str) -> None:
    # mkstemp creates a new file exclusively, so it never follows a symlink
    # left in the folder.
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(text)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _write_client(folder: Path, client: Client) -> None:
    profile = client.model_dump(exclude={"brand"})
    _write_atomic(
        folder / PROFILE_FILE,
        yaml.safe_dump(profile, allow_unicode=True, sort_keys=False),
    )
    _write_atomic(folder / BRAND_FILE, client.brand)


def create_client(client: Client) -> Client:
    folder = _client_dir(client.id)
    try:
        folder.mkdir(parents=False)
    except FileExistsError as exc:
        raise ClientExists(client.id) from exc
    _write_client(folder, client)
    return client


def update_client(client: Client) -> Client:
    folder = _existing_client_dir(client.id)
    _write_client(folder, client)
    return client


def _asset_dir(client_id: str, kind: str, *, create: bool) -> Path:
    if kind not in ASSET_KINDS:
        raise AssetRejected("Unknown asset kind.")
    folder = _existing_client_dir(client_id)
    assets = folder / ASSETS_DIR
    kind_dir = assets / kind
    for path in (assets, kind_dir):
        if path.is_symlink():
            raise AssetRejected("Asset folders cannot be symbolic links.")
        if create:
            path.mkdir(exist_ok=True)
    return kind_dir


def list_assets(client_id: str) -> list[Asset]:
    _existing_client_dir(client_id)
    assets: list[Asset] = []
    for kind in ASSET_KINDS:
        try:
            folder = _asset_dir(client_id, kind, create=False)
        except AssetRejected:
            continue
        if not folder.is_dir():
            continue
        for path in sorted(folder.iterdir()):
            if path.is_file() and not path.is_symlink() and ASSET_NAME.match(path.name):
                assets.append(
                    Asset(kind=kind, name=path.name, size=path.stat().st_size)
                )
    return assets


def check_asset_name(kind: str, name: str) -> None:
    if kind not in ASSET_KINDS:
        raise AssetRejected("Unknown asset kind.")
    if len(name) > MAX_ASSET_NAME_LENGTH or not ASSET_NAME.match(name):
        raise AssetRejected("Invalid asset file name.")
    if Path(name).suffix.lower() not in ASSET_KINDS[kind]:
        raise AssetRejected(f"This file type is not allowed for {kind}.")


def asset_path(client_id: str, kind: str, name: str) -> Path:
    """Return one of the client's own asset files, refusing symbolic links."""
    check_asset_name(kind, name)
    path = _asset_dir(client_id, kind, create=False) / name
    if path.is_symlink() or not path.is_file():
        raise AssetRejected(f"Not found for this client: {name}.")
    return path


def save_asset(client_id: str, kind: str, name: str, source: BinaryIO) -> Asset:
    """Copy an uploaded file into the client's assets, never overwriting one."""
    check_asset_name(kind, name)
    path = _asset_dir(client_id, kind, create=True) / name
    try:
        target = path.open("xb")
    except FileExistsError as exc:
        raise AssetExists(name) from exc
    size = 0
    try:
        with target:
            while chunk := source.read(COPY_CHUNK_BYTES):
                size += len(chunk)
                if size > MAX_ASSET_BYTES:
                    raise AssetTooLarge(name)
                target.write(chunk)
    except BaseException:
        # Remove the partial copy; the name did not exist before this upload.
        path.unlink(missing_ok=True)
        raise
    return Asset(kind=kind, name=name, size=size)
