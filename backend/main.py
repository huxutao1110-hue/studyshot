import json
import os
import secrets
import shutil
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import jwt
import hashlib
import hmac
import base64
import ipaddress
import socket
from dotenv import dotenv_values, load_dotenv
from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text, create_engine, select, Column
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from ai_providers import (
    ALLOWED_PROVIDERS,
    DEFAULT_PROVIDER,
    DEFAULT_USER_PROMPT,
    MODEL_API_CONFIGS,
    PROVIDER_OPTIONS,
    make_redacted,
    solve_image,
)

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
WEB_STATIC_DIR = BASE_DIR.parent / "web" / "static"
UPLOAD_DIR = BASE_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
ENV_PATH = BASE_DIR / ".env"
load_dotenv(ENV_PATH)
DB_URL = os.getenv("DATABASE_URL", f"sqlite:///{BASE_DIR / 'studyshot.sqlite3'}")
JWT_SECRET = os.getenv("JWT_SECRET", "dev-change-me-please")
JWT_ALG = "HS256"
TOKEN_EXPIRE_DAYS = int(os.getenv("TOKEN_EXPIRE_DAYS", "14"))
SETTINGS_PATH = BASE_DIR / "shared_settings.json"
DEFAULT_SHARED_PROVIDER = os.getenv("DEFAULT_SHARED_PROVIDER", DEFAULT_PROVIDER)
if DEFAULT_SHARED_PROVIDER not in ALLOWED_PROVIDERS:
    DEFAULT_SHARED_PROVIDER = DEFAULT_PROVIDER


PASSWORD_ITERATIONS = 260000


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS)
    return "pbkdf2_sha256${}${}${}".format(
        PASSWORD_ITERATIONS,
        base64.b64encode(salt).decode("ascii"),
        base64.b64encode(dk).decode("ascii"),
    )


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        if not stored_hash or not stored_hash.startswith("pbkdf2_sha256$"):
            return False
        _, iter_s, salt_b64, dk_b64 = stored_hash.split("$", 3)
        iterations = int(iter_s)
        salt = base64.b64decode(salt_b64.encode("ascii"))
        expected = base64.b64decode(dk_b64.encode("ascii"))
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False

engine = create_engine(DB_URL, connect_args={"check_same_thread": False} if DB_URL.startswith("sqlite") else {})
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    username = Column(String(80), unique=True, index=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class Device(Base):
    __tablename__ = "devices"
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey("users.id"), index=True, nullable=False)
    name = Column(String(120), default="unknown")
    # 主设备/受信任设备可以看完整结果；其他设备只能看摘要。
    trusted = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class Job(Base):
    __tablename__ = "jobs"
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey("users.id"), index=True, nullable=False)
    owner_device_id = Column(String, ForeignKey("devices.id"), index=True, nullable=False)
    provider = Column(String(50), default="qwen_vl")
    prompt = Column(Text, default="")
    image_path = Column(Text, nullable=False)
    status = Column(String(30), default="queued")
    result = Column(Text, nullable=True)
    redacted_result = Column(Text, nullable=True)
    error = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow)


Base.metadata.create_all(engine)


class SharedModelRequest(BaseModel):
    provider: str


class ModelApiConfigRequest(BaseModel):
    values: dict[str, str] = {}


def model_api_config_for(provider: str) -> dict:
    provider = (provider or "").strip().lower()
    config = MODEL_API_CONFIGS.get(provider)
    if not config:
        raise HTTPException(status_code=400, detail=f"不支持的 provider: {provider}")
    return config


def read_env_file_values() -> dict[str, str]:
    if not ENV_PATH.exists():
        return {}
    values = {}
    try:
        for key, value in dotenv_values(ENV_PATH).items():
            if key:
                values[key] = "" if value is None else str(value)
    except Exception:
        return {}
    return values


def get_config_value(name: str) -> str:
    file_values = read_env_file_values()
    if name in file_values:
        return file_values[name]
    return os.getenv(name, "")


def model_api_field_views(provider: str) -> list[dict]:
    config = model_api_config_for(provider)
    fields = []
    for spec in config["fields"]:
        name = spec["name"]
        value = get_config_value(name)
        secret = bool(spec.get("secret"))
        fields.append({
            "name": name,
            "label": spec.get("label", name),
            "secret": secret,
            "configured": bool(value),
            "value": "" if secret else value,
            "display_value": "已配置" if secret and value else ("未配置" if secret else value),
            "placeholder": "留空不改" if secret and value else "",
        })
    return fields


def update_env_values(updates: dict[str, str]) -> None:
    if not updates:
        return

    if ENV_PATH.exists():
        lines = ENV_PATH.read_text(encoding="utf-8").splitlines()
    else:
        lines = []

    key_lines = {}
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key = stripped.split("=", 1)[0].strip()
        if key and key not in key_lines:
            key_lines[key] = idx

    for key, value in updates.items():
        safe_value = str(value).replace("\r", "").replace("\n", "").strip()
        os.environ[key] = safe_value
        env_line = f"{key}={safe_value}"
        if key in key_lines:
            lines[key_lines[key]] = env_line
        else:
            if lines and lines[-1].strip():
                lines.append("")
            lines.append(env_line)

    ENV_PATH.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def clear_env_values(keys: set[str]) -> list[str]:
    if not keys:
        return []

    for key in keys:
        os.environ.pop(key, None)

    if not ENV_PATH.exists():
        return sorted(keys)

    lines = ENV_PATH.read_text(encoding="utf-8").splitlines()
    kept_lines = []
    cleared = set()

    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in keys:
                cleared.add(key)
                continue
        kept_lines.append(line)

    ENV_PATH.write_text("\n".join(kept_lines).rstrip() + ("\n" if kept_lines else ""), encoding="utf-8")
    return sorted(cleared or keys)


def load_shared_settings() -> dict:
    if SETTINGS_PATH.exists():
        try:
            data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    data = {
        "provider": DEFAULT_SHARED_PROVIDER,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        SETTINGS_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass
    return data


def save_shared_settings(provider: str) -> dict:
    provider = (provider or "").strip()
    if provider not in ALLOWED_PROVIDERS:
        raise HTTPException(status_code=400, detail=f"不支持的 provider: {provider}")
    data = {
        "provider": provider,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    SETTINGS_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def get_shared_provider() -> str:
    data = load_shared_settings()
    provider = (data.get("provider") or DEFAULT_SHARED_PROVIDER).strip()
    if provider not in ALLOWED_PROVIDERS:
        provider = DEFAULT_SHARED_PROVIDER
    return provider


def local_ipv4_addresses() -> list[str]:
    addresses = set()

    try:
        hostname = socket.gethostname()
        for item in socket.gethostbyname_ex(hostname)[2]:
            addresses.add(item)
    except Exception:
        pass

    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            addresses.add(info[4][0])
    except Exception:
        pass

    for target in [("8.8.8.8", 80), ("1.1.1.1", 80)]:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(target)
                addresses.add(s.getsockname()[0])
        except Exception:
            pass

    cleaned = []
    for value in addresses:
        try:
            ip = ipaddress.ip_address(value)
        except ValueError:
            continue
        if ip.version != 4 or ip.is_loopback or ip.is_unspecified or ip.is_link_local:
            continue
        cleaned.append(str(ip))

    def sort_key(value: str):
        ip = ipaddress.ip_address(value)
        return (0 if ip.is_private else 1, value)

    return sorted(set(cleaned), key=sort_key)


app = FastAPI(title="StudyShot API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ALLOW_ORIGINS", "*").split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
if WEB_STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=WEB_STATIC_DIR), name="static")


class AuthRequest(BaseModel):
    username: str
    password: str
    device_name: str = "desktop"
    trusted_device: bool = False


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    device_id: str
    trusted_device: bool


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def make_token(user_id: str, device_id: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "device_id": device_id,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(days=TOKEN_EXPIRE_DAYS)).timestamp()),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALG)


def current_identity(authorization: Optional[str] = None, db: Session = Depends(get_db)):
    # FastAPI cannot directly inject Authorization here without Header in this compact sample.
    raise RuntimeError("Use current_identity_from_header")


from fastapi import Header  # noqa: E402


def current_identity_from_header(authorization: Optional[str] = Header(default=None), db: Session = Depends(get_db)):
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="缺少 Bearer Token")
    token = authorization.split(" ", 1)[1]
    try:
        data = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALG])
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Token 无效或已过期")
    user_id = data.get("sub")
    device_id = data.get("device_id")
    device = db.get(Device, device_id)
    user = db.get(User, user_id)
    if not user or not device or device.user_id != user.id:
        raise HTTPException(status_code=401, detail="登录状态无效")
    return user, device


@app.get("/health")
def health():
    return {"ok": True, "time": datetime.utcnow().isoformat(), "web_result_mode": "show_full"}


@app.get("/network/ips")
def network_ips(request: Request):
    port = request.url.port or int(os.getenv("SERVER_PORT", "18000"))
    server_ips = local_ipv4_addresses()
    return {
        "hostname": socket.gethostname(),
        "port": port,
        "local_url": f"http://127.0.0.1:{port}",
        "server_ips": server_ips,
        "access_urls": [f"http://{ip}:{port}" for ip in server_ips],
        "client_ip": request.client.host if request.client else "",
    }


@app.post("/auth/register", response_model=AuthResponse)
def register(req: AuthRequest, db: Session = Depends(get_db)):
    username = req.username.strip().lower()
    if not username or len(req.password) < 6:
        raise HTTPException(status_code=400, detail="用户名不能为空，密码至少 6 位")
    existing = db.scalar(select(User).where(User.username == username))
    if existing:
        raise HTTPException(status_code=409, detail="用户名已存在")
    user = User(username=username, password_hash=hash_password(req.password))
    db.add(user)
    db.flush()
    # 第一次注册的设备通常就是主设备，默认可信。
    device = Device(user_id=user.id, name=req.device_name, trusted=True)
    db.add(device)
    db.commit()
    return AuthResponse(access_token=make_token(user.id, device.id), device_id=device.id, trusted_device=device.trusted)


@app.post("/auth/login", response_model=AuthResponse)
def login(req: AuthRequest, db: Session = Depends(get_db)):
    username = req.username.strip().lower()
    user = db.scalar(select(User).where(User.username == username))
    if not user or not verify_password(req.password, user.password_hash):
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    device = Device(user_id=user.id, name=req.device_name, trusted=bool(req.trusted_device))
    db.add(device)
    db.commit()
    return AuthResponse(access_token=make_token(user.id, device.id), device_id=device.id, trusted_device=device.trusted)


@app.post("/jobs/upload")
def upload_job(
    background: BackgroundTasks,
    file: UploadFile = File(...),
    provider: str = Form(""),
    prompt: str = Form(DEFAULT_USER_PROMPT),
    identity=Depends(current_identity_from_header),
    db: Session = Depends(get_db),
):
    user, device = identity
    provider = (provider or "").strip() or get_shared_provider()
    suffix = Path(file.filename or "shot.png").suffix.lower() or ".png"
    if suffix not in {".png", ".jpg", ".jpeg", ".webp"}:
        raise HTTPException(status_code=400, detail="仅支持 png/jpg/jpeg/webp")
    job_id = str(uuid.uuid4())
    user_dir = UPLOAD_DIR / user.id
    user_dir.mkdir(parents=True, exist_ok=True)
    saved_path = user_dir / f"{job_id}{suffix}"
    with saved_path.open("wb") as out:
        shutil.copyfileobj(file.file, out)
    job = Job(
        id=job_id,
        user_id=user.id,
        owner_device_id=device.id,
        provider=provider,
        prompt=prompt,
        image_path=str(saved_path),
        status="queued",
    )
    db.add(job)
    db.commit()
    background.add_task(process_job, job_id)
    return {"job_id": job_id, "status": "queued"}


def process_job(job_id: str):
    db = SessionLocal()
    try:
        job = db.get(Job, job_id)
        if not job:
            return
        job.status = "running"
        job.updated_at = datetime.utcnow()
        db.commit()
        try:
            answer = solve_image(job.image_path, job.prompt, job.provider)
            job.result = answer
            job.redacted_result = make_redacted(answer)
            job.status = "done"
        except Exception as exc:
            job.status = "error"
            job.error = str(exc)
            job.redacted_result = f"处理失败：{exc}"
        job.updated_at = datetime.utcnow()
        db.commit()
    finally:
        db.close()


def job_image_path(job: Job) -> Optional[Path]:
    if not getattr(job, "image_path", None):
        return None
    try:
        path = Path(job.image_path).resolve()
        upload_root = UPLOAD_DIR.resolve()
        if not path.is_file() or not path.is_relative_to(upload_root):
            return None
        return path
    except Exception:
        return None


def job_view(job: Job, device: Device) -> dict:
    can_view_full = True  # show full results on web console
    image_path = job_image_path(job)
    can_view_image = can_view_full and image_path is not None
    return {
        "id": job.id,
        "provider": job.provider,
        "prompt": job.prompt if can_view_full else "已隐藏",
        "status": job.status,
        "created_at": job.created_at.isoformat(),
        "updated_at": job.updated_at.isoformat(),
        "can_view_full": can_view_full,
        "result": job.result if can_view_full else job.redacted_result,
        "error": job.error if can_view_full else None,
        "has_image": image_path is not None,
        "can_view_image": can_view_image,
        "image_endpoint": f"/jobs/{job.id}/image" if can_view_image else None,
    }




@app.post("/jobs/clear")
def clear_jobs(identity=Depends(current_identity_from_header), db: Session = Depends(get_db)):
    user, device = identity
    jobs = db.scalars(select(Job).where(Job.user_id == user.id)).all()

    deleted = 0
    for job in jobs:
        try:
            if getattr(job, "image_path", None):
                Path(job.image_path).unlink(missing_ok=True)
        except Exception:
            pass
        db.delete(job)
        deleted += 1

    db.commit()
    return {"ok": True, "deleted": deleted}


@app.get("/jobs")
def list_jobs(identity=Depends(current_identity_from_header), db: Session = Depends(get_db)):
    user, device = identity
    jobs = db.scalars(select(Job).where(Job.user_id == user.id).order_by(Job.created_at.desc()).limit(50)).all()
    return [job_view(job, device) for job in jobs]


@app.get("/jobs/{job_id}")
def get_job(job_id: str, identity=Depends(current_identity_from_header), db: Session = Depends(get_db)):
    user, device = identity
    job = db.get(Job, job_id)
    if not job or job.user_id != user.id:
        raise HTTPException(status_code=404, detail="任务不存在")
    return job_view(job, device)


@app.get("/jobs/{job_id}/image")
def get_job_image(job_id: str, identity=Depends(current_identity_from_header), db: Session = Depends(get_db)):
    user, device = identity
    job = db.get(Job, job_id)
    if not job or job.user_id != user.id:
        raise HTTPException(status_code=404, detail="任务不存在")

    file_path = job_image_path(job)
    if file_path is None:
        raise HTTPException(status_code=404, detail="截图文件不存在")

    media_type = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
    }.get(file_path.suffix.lower(), "application/octet-stream")

    return FileResponse(file_path, media_type=media_type, filename=file_path.name)


@app.get("/settings/providers")
def read_providers():
    return {
        "default_provider": DEFAULT_SHARED_PROVIDER,
        "providers": PROVIDER_OPTIONS,
    }


@app.get("/settings/shared-model")
def read_shared_model(identity=Depends(current_identity_from_header)):
    user, device = identity
    data = load_shared_settings()
    provider = (data.get("provider") or DEFAULT_SHARED_PROVIDER).strip()
    if provider not in ALLOWED_PROVIDERS:
        provider = DEFAULT_SHARED_PROVIDER
    return {"provider": provider, "updated_at": data.get("updated_at")}


@app.post("/settings/shared-model")
def update_shared_model(req: SharedModelRequest, identity=Depends(current_identity_from_header)):
    user, device = identity
    data = save_shared_settings(req.provider)
    return {"ok": True, "provider": data["provider"], "updated_at": data["updated_at"]}


@app.get("/settings/model-api/{provider}")
def read_model_api_config(provider: str, identity=Depends(current_identity_from_header)):
    user, device = identity
    config = model_api_config_for(provider)
    return {
        "provider": provider,
        "label": config["label"],
        "fields": model_api_field_views(provider),
    }


@app.post("/settings/model-api/{provider}")
def update_model_api_config(
    provider: str,
    req: ModelApiConfigRequest,
    identity=Depends(current_identity_from_header),
):
    user, device = identity
    config = model_api_config_for(provider)
    specs = {field["name"]: field for field in config["fields"]}
    updates = {}

    for name, raw_value in (req.values or {}).items():
        if name not in specs:
            continue
        value = str(raw_value or "").strip()
        if not value:
            continue
        if specs[name].get("secret") and value in {"已配置", "未配置"}:
            continue
        updates[name] = value

    update_env_values(updates)
    return {
        "ok": True,
        "provider": provider,
        "label": config["label"],
        "updated": sorted(updates.keys()),
        "fields": model_api_field_views(provider),
    }


@app.post("/settings/model-api/{provider}/clear")
def clear_model_api_config(provider: str, identity=Depends(current_identity_from_header)):
    user, device = identity
    config = model_api_config_for(provider)
    keys = {field["name"] for field in config["fields"] if field.get("secret")}
    cleared = clear_env_values(keys)
    return {
        "ok": True,
        "provider": provider,
        "label": config["label"],
        "cleared": cleared,
        "fields": model_api_field_views(provider),
    }


@app.get("/")
def web_home():
    index = WEB_STATIC_DIR / "index.html"
    return FileResponse(index)


@app.get("/help")
def web_help():
    help_page = WEB_STATIC_DIR / "help.html"
    return FileResponse(help_page)
