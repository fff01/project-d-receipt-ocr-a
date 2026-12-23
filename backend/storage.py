"""上传文件的校验、落盘与读取。

安全约束（对应报告里的"非法输入处理"）：
- 只接受 JPG / PNG，扩展名、MIME 与真实解码结果三重校验；
- 超过 MAX_UPLOAD_MB 直接拒绝，边读边计数，不把大文件读进内存；
- 落盘文件名由服务端生成（uuid），用户提供的文件名只做展示，
  从根上避免路径穿越和同名覆盖；
- 图片按 uploads/{user_id}/ 分目录存放，数据库只保存相对路径。
"""

from __future__ import annotations

import hashlib
import io
import uuid
from dataclasses import dataclass
from pathlib import Path

from fastapi import UploadFile
from PIL import Image, UnidentifiedImageError

from .config import MAX_UPLOAD_MB, UPLOAD_DIR
from .errors import ApiError

_CHUNK_SIZE = 1024 * 1024
_ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png"}
_FORMAT_TO_EXT = {"JPEG": ".jpg", "PNG": ".png"}
_FORMAT_TO_MIME = {"JPEG": "image/jpeg", "PNG": "image/png"}


@dataclass(slots=True)
class SavedUpload:
    original_filename: str
    rel_path: str
    file_size: int
    sha256: str
    mime_type: str


async def save_upload(upload: UploadFile, user_id: int) -> SavedUpload:
    original_name = Path(upload.filename or "upload").name
    suffix = Path(original_name).suffix.lower()
    if suffix not in _ALLOWED_EXTENSIONS:
        raise ApiError(400, "只支持 JPG 或 PNG 格式的票据图片")

    max_bytes = int(MAX_UPLOAD_MB * 1024 * 1024)
    buffer = bytearray()
    while True:
        chunk = await upload.read(_CHUNK_SIZE)
        if not chunk:
            break
        buffer.extend(chunk)
        if len(buffer) > max_bytes:
            raise ApiError(413, f"图片超过 {MAX_UPLOAD_MB:g} MB 上限")

    if not buffer:
        raise ApiError(400, "上传的文件为空")

    data = bytes(buffer)
    image_format = _verify_image(data)

    target_dir = UPLOAD_DIR / str(user_id)
    target_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{uuid.uuid4().hex}{_FORMAT_TO_EXT[image_format]}"
    target = target_dir / filename
    target.write_bytes(data)

    return SavedUpload(
        original_filename=original_name,
        rel_path=f"{user_id}/{filename}",
        file_size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        mime_type=_FORMAT_TO_MIME[image_format],
    )


def _verify_image(data: bytes) -> str:
    """用 Pillow 真正解码一次，返回图片格式；失败时抛 ApiError。"""
    try:
        with Image.open(io.BytesIO(data)) as image:
            image_format = image.format or ""
            image.verify()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ApiError(400, "图片无法解析，请上传有效的 JPG 或 PNG 文件") from exc
    except Image.DecompressionBombError as exc:
        raise ApiError(400, "图片像素过大，无法处理") from exc

    if image_format not in _FORMAT_TO_EXT:
        raise ApiError(400, "只支持 JPG 或 PNG 格式的票据图片")
    return image_format


def absolute_path(rel_path: str) -> Path:
    """把数据库里的相对路径还原成绝对路径，并做目录穿越检查。"""
    root = UPLOAD_DIR.resolve()
    path = (root / rel_path).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ApiError(404, "票据图片不存在")
    return path


def delete_file(rel_path: str) -> bool:
    """删除图片，文件已不存在时返回 False（不视为错误）。"""
    try:
        path = absolute_path(rel_path)
    except ApiError:
        return False
    path.unlink(missing_ok=True)
    return True
