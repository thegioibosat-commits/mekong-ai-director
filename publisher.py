"""Đăng video đa nền tảng: Facebook / TikTok / YouTube / Instagram / Zalo.

Thông tin kết nối dán ngay trong tool được lưu phía máy chủ vào một file
riêng trong DATA_DIR (quyền 0600, xem set_credentials_file). Nếu trong tool
chưa có thì đọc biến môi trường máy chủ như cách cũ. Giá trị đã lưu không
bao giờ gửi lại trình duyệt hay ghi log: giao diện chỉ thấy trạng thái
Đã kết nối / Chưa kết nối. Nền tảng chưa kết nối thì báo lỗi rõ ràng,
tuyệt đối không giả thành công: chỉ trả URL bài đăng khi nền tảng xác
nhận thật.
"""
import json, mimetypes, os, threading, time, urllib.error, urllib.parse
import urllib.request, uuid
from pathlib import Path

PLATFORMS = {
    "facebook": {
        "label": "Facebook",
        "env": ["FACEBOOK_PAGE_ID", "FACEBOOK_PAGE_ACCESS_TOKEN"],
        "fields": [
            {"env": "FACEBOOK_PAGE_ID", "secret": False, "numeric": True,
             "label": "Mã số Fanpage (Page ID)",
             "hint": "Dãy số của Fanpage muốn đăng bài, không phải tên Fanpage."},
            {"env": "FACEBOOK_PAGE_ACCESS_TOKEN", "secret": True,
             "label": "Chìa khoá đăng bài của Fanpage (Page Access Token)",
             "hint": "Chìa khoá riêng của Fanpage, không phải mật khẩu Facebook."},
        ],
        "guide": "Đăng Reels qua Fanpage (không đăng Reels lên trang cá nhân được). "
                 "Dán mã số Fanpage và chìa khoá đăng bài vào 2 ô bên dưới ngay "
                 "trong tool rồi bấm Lưu kết nối, không cần vào Railway nữa.",
    },
    "tiktok": {
        "label": "TikTok",
        "env": ["TIKTOK_ACCESS_TOKEN"],
        "fields": [
            {"env": "TIKTOK_ACCESS_TOKEN", "secret": True,
             "label": "Chìa khoá đăng bài TikTok (Access Token)",
             "hint": "Chìa khoá của ứng dụng TikTok đã được duyệt đăng bài, "
                     "không phải mật khẩu TikTok."},
        ],
        "guide": "Cần ứng dụng TikTok đăng bài đã được TikTok duyệt. Dán chìa "
                 "khoá đăng bài vào ô bên dưới ngay trong tool rồi bấm Lưu "
                 "kết nối, không cần vào Railway nữa.",
    },
    "youtube": {
        "label": "YouTube",
        "env": ["YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN"],
        "fields": [
            {"env": "YOUTUBE_CLIENT_ID", "secret": False,
             "label": "Mã ứng dụng Google (Client ID)",
             "hint": "Mã ứng dụng trong trang quản lý Google của kênh."},
            {"env": "YOUTUBE_CLIENT_SECRET", "secret": True,
             "label": "Mật mã ứng dụng Google (Client Secret)",
             "hint": "Mật mã đi cùng mã ứng dụng ở trên."},
            {"env": "YOUTUBE_REFRESH_TOKEN", "secret": True,
             "label": "Chìa khoá giữ kết nối kênh (Refresh Token)",
             "hint": "Chìa khoá giúp tool giữ quyền đăng lên kênh YouTube."},
        ],
        "guide": "Dán 3 thông tin kết nối kênh YouTube vào các ô bên dưới ngay "
                 "trong tool rồi bấm Lưu kết nối, không cần vào Railway nữa.",
    },
    "instagram": {
        "label": "Instagram",
        "env": ["INSTAGRAM_USER_ID", "INSTAGRAM_ACCESS_TOKEN"],
        "fields": [
            {"env": "INSTAGRAM_USER_ID", "secret": False, "numeric": True,
             "label": "Mã số tài khoản Instagram (User ID)",
             "hint": "Dãy số của tài khoản Instagram muốn đăng, không phải tên tài khoản."},
            {"env": "INSTAGRAM_ACCESS_TOKEN", "secret": True,
             "label": "Chìa khoá đăng bài Instagram (Access Token)",
             "hint": "Chìa khoá đăng bài, không phải mật khẩu Instagram."},
        ],
        "guide": "Đăng Reels cần tài khoản Instagram Business/Creator đã nối với "
                 "Fanpage. Dán mã số tài khoản và chìa khoá đăng bài vào 2 ô bên "
                 "dưới ngay trong tool rồi bấm Lưu kết nối, không cần vào "
                 "Railway nữa.",
    },
    "zalo": {
        "label": "Zalo",
        "env": [],
        "fields": [],
        "guide": "Zalo chưa có kết nối đăng bài chính thức cho tài khoản cá nhân, "
                 "nên tool không có ô dán thông tin cho Zalo. Muốn đăng Zalo thì "
                 "đăng nhập Zalo Web bằng mã QR để đăng tay; tool không giả "
                 "đăng tự động.",
    },
}


class PublishError(Exception):
    pass


def _env(name):
    return (os.environ.get(name) or "").strip()


# ---- Lưu thông tin kết nối dán trong tool (phía máy chủ, quyền 0600) ----
# File JSON riêng trong DATA_DIR: {"facebook": {"FACEBOOK_PAGE_ID": "...",
# ...}, ...}. Chỉ máy chủ đọc; không trả giá trị ra giao diện, không log.
_CRED_LOCK = threading.Lock()
_CRED_FILE = None


def set_credentials_file(path):
    """app.py gọi lúc khởi động để chỉ đúng DATA_DIR của tool."""
    global _CRED_FILE
    _CRED_FILE = Path(path)


def _credentials_file():
    if _CRED_FILE is not None:
        return _CRED_FILE
    override = (os.environ.get("PUBLISHER_CREDENTIALS_FILE") or "").strip()
    if override:
        return Path(override)
    data = (os.environ.get("DATA_DIR") or os.environ.get("STUDIO_DATA_DIR")
            or "").strip()
    base = Path(data) if data else Path(__file__).resolve().parent / "data"
    return base / "publisher_credentials.json"


def _load_saved():
    """Đọc thông tin đã lưu trong tool. File hỏng/thiếu = coi như chưa lưu,
    không làm sập tool và không in nội dung file ra log."""
    try:
        raw = json.loads(_credentials_file().read_text(encoding="utf-8"))
    except Exception:
        return {}
    out = {}
    if not isinstance(raw, dict):
        return out
    for key, cfg in PLATFORMS.items():
        vals = raw.get(key)
        if not isinstance(vals, dict):
            continue
        clean = {}
        for name in cfg["env"]:
            v = vals.get(name)
            if isinstance(v, str) and v.strip():
                clean[name] = v.strip()
        if clean:
            out[key] = clean
    return out


def _save_saved(saved):
    """Ghi nguyên tử (file tạm rồi đổi tên), quyền 0600 ngay từ lúc tạo
    để không có khoảnh khắc file đọc được bởi người khác trên máy."""
    path = _credentials_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(saved, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(path)
        os.chmod(path, 0o600)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass


_ENV_PLATFORM = {name: key for key, cfg in PLATFORMS.items()
                 for name in cfg["env"]}


def _cred(name):
    """Thông tin đã lưu trong tool trước; không có mới đọc biến môi
    trường như cách cũ."""
    platform = _ENV_PLATFORM.get(name)
    if platform:
        v = (_load_saved().get(platform) or {}).get(name)
        if v:
            return v
    return _env(name)


def connection_status():
    saved_all = _load_saved()
    out = []
    for key, cfg in PLATFORMS.items():
        if key == "zalo":
            out.append({"id": key, "label": cfg["label"], "connected": False,
                        "status": "Chưa kết nối chính thức", "guide": cfg["guide"],
                        "env": [], "fields": [], "saved_in_tool": False,
                        "can_delete": False, "check_note": ""})
            continue
        saved = saved_all.get(key) or {}
        fields, missing = [], []
        for f in cfg["fields"]:
            in_tool = bool(saved.get(f["env"]))
            on_server = bool(_env(f["env"]))
            if not in_tool and not on_server:
                missing.append(f["env"])
            fields.append({"env": f["env"], "label": f["label"],
                           "hint": f["hint"], "secret": bool(f["secret"]),
                           "numeric": bool(f.get("numeric")),
                           "saved_in_tool": in_tool,
                           "set_on_server": on_server})
        connected = not missing
        saved_in_tool = bool(saved)
        if connected and saved_in_tool:
            source = "Đang dùng thông tin đã lưu trong tool."
        elif connected:
            source = ("Đang dùng thông tin đã đặt sẵn trên máy chủ. "
                      "Dán thông tin mới vào ô bên dưới nếu muốn đổi ngay "
                      "trong tool.")
        else:
            source = ""
        out.append({"id": key, "label": cfg["label"],
                    "connected": connected,
                    "status": "Đã kết nối" if connected else "Chưa kết nối",
                    "guide": cfg["guide"], "env": cfg["env"],
                    "fields": fields, "missing_env": missing,
                    "saved_in_tool": saved_in_tool,
                    "can_delete": saved_in_tool, "source_note": source,
                    # Chỉ Facebook kiểm tra thật được; nền tảng khác nói rõ
                    # là đã lưu nhưng chưa kiểm tra, không báo giả.
                    "check_note": ("Đã lưu, chưa kiểm tra: tool chưa kiểm tra "
                                   "thật được nền tảng này, lần đăng đầu tiên "
                                   "sẽ biết kết nối có dùng được không."
                                   if connected and key != "facebook" else "")})
    return out


def is_connected(platform):
    return any(p["id"] == platform and p["connected"]
               for p in connection_status())


def save_connection(platform, values):
    """Lưu thông tin kết nối dán trong tool. Trả lời chỉ có trạng thái,
    không bao giờ kèm giá trị vừa dán."""
    cfg = PLATFORMS.get(platform)
    if cfg is None:
        raise ValueError("Nền tảng này tool không hỗ trợ.")
    if platform == "zalo" or not cfg["fields"]:
        raise ValueError("Zalo chưa có kết nối đăng bài chính thức nên tool "
                         "không lưu thông tin kết nối cho Zalo.")
    if not isinstance(values, dict):
        raise ValueError("Chưa dán thông tin kết nối.")
    clean = {}
    for f in cfg["fields"]:
        v = values.get(f["env"])
        v = v.strip() if isinstance(v, str) else ""
        if not v:
            raise ValueError(f"Còn thiếu: {f['label']}. Dán đủ rồi bấm "
                             "Lưu kết nối lại giúp em.")
        if len(v) > 4096:
            raise ValueError(f"{f['label']} dài bất thường, kiểm tra lại "
                             "xem có dán thừa chữ không giúp em.")
        if any(ch.isspace() for ch in v):
            raise ValueError(f"{f['label']} đang có khoảng trắng ở giữa, "
                             "thường là dán thừa chữ. Dán lại đúng một "
                             "dãy liền giúp em.")
        if f.get("numeric") and not v.isdigit():
            raise ValueError(f"{f['label']} phải là dãy số. Kiểm tra lại "
                             "xem có dán nhầm tên tài khoản không giúp em.")
        clean[f["env"]] = v
    with _CRED_LOCK:
        saved = _load_saved()
        saved[platform] = clean
        _save_saved(saved)
    if platform == "facebook":
        msg = ("Đã lưu kết nối Facebook trong tool. Bấm Kiểm tra kết nối "
               "để xem có đúng Fanpage không giúp em.")
    else:
        msg = (f"Đã lưu kết nối {cfg['label']} trong tool. Đã lưu, chưa "
               "kiểm tra: tool chưa kiểm tra thật được nền tảng này, lần "
               "đăng đầu tiên sẽ biết kết nối có dùng được không.")
    return {"ok": True, "message": msg, "connections": connection_status()}


def delete_connection(platform):
    cfg = PLATFORMS.get(platform)
    if cfg is None:
        raise ValueError("Nền tảng này tool không hỗ trợ.")
    with _CRED_LOCK:
        saved = _load_saved()
        had = platform in saved
        if had:
            del saved[platform]
            _save_saved(saved)
    if had:
        msg = f"Đã xoá kết nối {cfg['label']} đã lưu trong tool."
        # Còn thông tin đặt sẵn trên máy chủ thì vẫn kết nối: nói rõ để
        # không tưởng xoá xong là ngắt hẳn.
        if any(_env(n) for n in cfg["env"]) and is_connected(platform):
            msg += (" Nhưng máy chủ vẫn còn thông tin đặt sẵn từ trước "
                    "nên tool vẫn đang kết nối bằng thông tin đó.")
    else:
        msg = (f"Trong tool chưa có kết nối {cfg['label']} nào đã lưu "
               "để xoá.")
    return {"ok": True, "message": msg, "connections": connection_status()}


def _graph_get(path, token):
    """Gọi Facebook Graph API bằng chìa khoá trong tiêu đề gửi đi, không
    để chìa khoá nằm trên địa chỉ. Trả (dữ liệu, lỗi) — lỗi chỉ gồm mã
    số của Facebook, không kèm chìa khoá."""
    req = urllib.request.Request(
        f"https://graph.facebook.com/v21.0/{path}",
        headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return _json_body(r.read()), None
    except urllib.error.HTTPError as e:
        err = _json_body(e.read() if e.fp else b"").get("error")
        if not isinstance(err, dict):
            err = {}
        return None, {"code": err.get("code"), "subcode": err.get("error_subcode"),
                      "http": e.code}
    except Exception:
        return None, {"code": None, "subcode": None, "http": None}


def test_facebook():
    """Kiểm tra thật với Facebook: chìa khoá còn dùng được không và có
    đúng là chìa khoá của Fanpage đã dán không."""
    page = _cred("FACEBOOK_PAGE_ID")
    token = _cred("FACEBOOK_PAGE_ACCESS_TOKEN")
    if not page or not token:
        return {"ok": False, "checked": False,
                "message": "Chưa kết nối Facebook nên chưa kiểm tra được. "
                           "Dán đủ mã số Fanpage và chìa khoá đăng bài "
                           "rồi bấm Lưu kết nối trước giúp em."}
    me, err = _graph_get("me?fields=id,name", token)
    if err is not None:
        if err["code"] == 190:
            msg = ("Chìa khoá đăng bài không dùng được: có thể đã hết hạn, "
                   "đã bị thu hồi, hoặc dán nhầm chìa khoá khác. Lấy chìa "
                   "khoá mới của Fanpage rồi dán lại giúp em.")
        elif err["http"] is None or err["code"] is None:
            # Không có mã lỗi của Facebook = chưa chắc đã tới được
            # Facebook (mạng/máy chủ chặn tạm), không kết luận sai token.
            msg = ("Tool chưa gọi được tới Facebook để kiểm tra (mạng "
                   "chưa thông hoặc Facebook đang chặn tạm). Chưa kết "
                   "luận được kết nối đúng hay sai, thử lại sau giúp em.")
        else:
            msg = ("Facebook không nhận chìa khoá đăng bài này. Kiểm tra "
                   "lại xem đã dán đúng chìa khoá của Fanpage chưa giúp em.")
        return {"ok": False, "checked": True, "message": msg}
    if str(me.get("id") or "") != str(page):
        who = (me.get("name") or "").strip()
        msg = ("Chìa khoá này không khớp mã số Fanpage đã dán"
               + (f": chìa khoá đang thuộc về “{who}”" if who else "")
               + ". Thường là dán nhầm chìa khoá của trang cá nhân hoặc "
                 "Fanpage khác. Dán đúng chìa khoá của Fanpage muốn đăng "
                 "bài giúp em.")
        return {"ok": False, "checked": True, "message": msg}
    info, err = _graph_get(f"{page}?fields=id,name", token)
    name = ((info or {}).get("name") or me.get("name") or "").strip()
    if err is not None or not name:
        return {"ok": False, "checked": True,
                "message": "Chìa khoá khớp mã số Fanpage đã dán nhưng "
                           "Facebook chưa cho tool đọc tên Fanpage. Kiểm "
                           "tra lại quyền của chìa khoá giúp em."}
    return {"ok": True, "checked": True, "page_name": name,
            "message": f"Đúng rồi: tool đang nối với Fanpage “{name}”. "
                       "Đăng bài sẽ lên Fanpage này."}


def test_connection(platform):
    cfg = PLATFORMS.get(platform)
    if cfg is None:
        raise ValueError("Nền tảng này tool không hỗ trợ.")
    if platform == "facebook":
        return test_facebook()
    if platform == "zalo":
        return {"ok": False, "checked": False,
                "message": "Zalo chưa có kết nối đăng bài chính thức nên "
                           "không có gì để kiểm tra. Đăng Zalo thì đăng "
                           "nhập Zalo Web bằng mã QR để đăng tay."}
    if not is_connected(platform):
        return {"ok": False, "checked": False,
                "message": f"Chưa kết nối {cfg['label']} nên chưa kiểm "
                           "tra được. Dán đủ thông tin rồi bấm Lưu kết "
                           "nối trước giúp em."}
    return {"ok": None, "checked": False,
            "message": f"Đã lưu, chưa kiểm tra: tool chưa kiểm tra thật "
                       f"được kết nối {cfg['label']}, nên chưa khẳng định "
                       "được là dùng được. Lần đăng đầu tiên sẽ biết rõ."}


def _http(method, url, data=None, headers=None, timeout=120):
    req = urllib.request.Request(url, data=data, method=method,
                                 headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read()
            return r.status, dict(r.headers), body
    except urllib.error.HTTPError as e:
        body = e.read() if e.fp else b""
        raise PublishError(f"{method} {urllib.parse.urlparse(url).netloc} "
                           f"trả {e.code}: {body[:400].decode('utf-8', 'ignore')}")


def _json_body(body):
    try:
        return json.loads(body.decode("utf-8", "ignore") or "{}")
    except Exception:
        return {}


def _caption(post, platform):
    ov = (post.get("overrides") or {}).get(platform) or {}
    parts = [ov.get("caption") or post.get("caption") or ""]
    tags = ov.get("hashtags") or post.get("hashtags") or ""
    if tags:
        parts.append(tags)
    return "\n".join(p.strip() for p in parts if p and p.strip()).strip()


def _title(post, platform):
    ov = (post.get("overrides") or {}).get(platform) or {}
    return (ov.get("title") or post.get("title") or "Video").strip()[:100]


def _privacy(post, platform, default="public"):
    ov = (post.get("overrides") or {}).get(platform) or {}
    v = (ov.get("privacy") or post.get("privacy") or default).lower()
    return v if v in ("public", "unlisted", "private") else default


def _multipart(fields, file_field, path):
    boundary = "----duynguyen" + uuid.uuid4().hex
    chunks = []
    for k, v in fields.items():
        chunks.append(f"--{boundary}\r\nContent-Disposition: form-data; "
                      f"name=\"{k}\"\r\n\r\n{v}\r\n".encode())
    mime = mimetypes.guess_type(path.name)[0] or "video/mp4"
    chunks.append(f"--{boundary}\r\nContent-Disposition: form-data; "
                  f"name=\"{file_field}\"; filename=\"{path.name}\"\r\n"
                  f"Content-Type: {mime}\r\n\r\n".encode())
    chunks.append(Path(path).read_bytes())
    chunks.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


# ---- Facebook Page Reels (video_reels 3 pha) / video thường ----
def post_facebook(post, path):
    page, token = _cred("FACEBOOK_PAGE_ID"), _cred("FACEBOOK_PAGE_ACCESS_TOKEN")
    if not page or not token:
        raise PublishError("Chưa kết nối Facebook.")
    if post.get("format", "reels") != "reels":
        fields = {"access_token": token, "title": _title(post, "facebook"),
                  "description": _caption(post, "facebook"),
                  "published": "false" if _privacy(post, "facebook") == "private" else "true"}
        data, ctype = _multipart(fields, "source", path)
        _, _, body = _http("POST", f"https://graph.facebook.com/v21.0/{page}/videos",
                           data, {"Content-Type": ctype}, timeout=600)
        vid = _json_body(body).get("id")
        if not vid:
            raise PublishError("Facebook không xác nhận video: "
                               + str(_json_body(body))[:300])
        return f"https://www.facebook.com/{page}/videos/{vid}"
    # Reels: start -> upload rupload -> finish publish. Chỉ Fanpage,
    # API không cho đăng Reels lên trang cá nhân.
    form = urllib.parse.urlencode({"upload_phase": "start",
                                   "access_token": token}).encode()
    _, _, body = _http("POST",
                       f"https://graph.facebook.com/v21.0/{page}/video_reels",
                       form, {"Content-Type": "application/x-www-form-urlencoded"})
    d = _json_body(body)
    video_id, upload_url = d.get("video_id"), d.get("upload_url")
    if not video_id or not upload_url:
        raise PublishError("Facebook không mở phiên đăng Reels (cần Fanpage + "
                           "token quyền đăng video): " + str(d)[:300])
    size = Path(path).stat().st_size
    _http("POST", upload_url, Path(path).read_bytes(),
          {"Authorization": f"OAuth {token}", "offset": "0",
           "file_size": str(size)}, timeout=1200)
    state = "DRAFT" if _privacy(post, "facebook") == "private" else "PUBLISHED"
    form = urllib.parse.urlencode({
        "upload_phase": "finish", "video_id": video_id,
        "video_state": state, "title": _title(post, "facebook"),
        "description": _caption(post, "facebook"),
        "access_token": token}).encode()
    _, _, body = _http("POST",
                       f"https://graph.facebook.com/v21.0/{page}/video_reels",
                       form, {"Content-Type": "application/x-www-form-urlencoded"})
    d = _json_body(body)
    if not (d.get("success") or d.get("video_id") or d.get("id")):
        raise PublishError("Facebook không xác nhận đăng Reels: " + str(d)[:300])
    return f"https://www.facebook.com/reel/{video_id}"


# ---- YouTube (OAuth refresh + resumable upload) ----
def post_youtube(post, path):
    cid, secret, refresh = (_cred("YOUTUBE_CLIENT_ID"),
                            _cred("YOUTUBE_CLIENT_SECRET"),
                            _cred("YOUTUBE_REFRESH_TOKEN"))
    if not (cid and secret and refresh):
        raise PublishError("Chưa kết nối YouTube.")
    form = urllib.parse.urlencode({
        "client_id": cid, "client_secret": secret,
        "refresh_token": refresh, "grant_type": "refresh_token"}).encode()
    _, _, body = _http("POST", "https://oauth2.googleapis.com/token", form,
                       {"Content-Type": "application/x-www-form-urlencoded"})
    token = _json_body(body).get("access_token")
    if not token:
        raise PublishError("YouTube không cấp access token (refresh token hết hạn?).")
    desc = _caption(post, "youtube")
    if post.get("format", "reels") == "reels" and "#shorts" not in desc.lower():
        desc = (desc + "\n#Shorts").strip()
    meta = {"snippet": {"title": _title(post, "youtube"),
                        "description": desc,
                        "categoryId": "22"},
            "status": {"privacyStatus": _privacy(post, "youtube"),
                       "selfDeclaredMadeForKids": False}}
    size = Path(path).stat().st_size
    _, headers, _ = _http(
        "POST",
        "https://www.googleapis.com/upload/youtube/v3/videos"
        "?uploadType=resumable&part=snippet,status",
        json.dumps(meta).encode(),
        {"Authorization": f"Bearer {token}",
         "Content-Type": "application/json; charset=UTF-8",
         "X-Upload-Content-Length": str(size),
         "X-Upload-Content-Type": "video/mp4"})
    session = headers.get("Location") or headers.get("location")
    if not session:
        raise PublishError("YouTube không mở phiên tải lên.")
    _, _, body = _http("PUT", session, Path(path).read_bytes(),
                       {"Content-Type": "video/mp4"}, timeout=1800)
    vid = _json_body(body).get("id")
    if not vid:
        raise PublishError("YouTube không xác nhận video: "
                           + body[:300].decode("utf-8", "ignore"))
    return f"https://www.youtube.com/watch?v={vid}"


# ---- TikTok Content Posting API (FILE_UPLOAD) ----
def post_tiktok(post, path):
    token = _cred("TIKTOK_ACCESS_TOKEN")
    if not token:
        raise PublishError("Chưa kết nối TikTok.")
    size = Path(path).stat().st_size
    chunk = min(size, 10 * 1024 * 1024)
    total_chunks = max(1, (size + chunk - 1) // chunk)
    privacy = {"public": "PUBLIC_TO_EVERYONE", "unlisted": "MUTUAL_FOLLOW_FRIENDS",
               "private": "SELF_ONLY"}[_privacy(post, "tiktok")]
    payload = {"post_info": {"title": (_caption(post, "tiktok")
                                       or _title(post, "tiktok"))[:2200],
                             "privacy_level": privacy,
                             "disable_duet": False, "disable_comment": False,
                             "disable_stitch": False},
               "source_info": {"source": "FILE_UPLOAD", "video_size": size,
                               "chunk_size": chunk,
                               "total_chunk_count": total_chunks}}
    _, _, body = _http(
        "POST",
        "https://open.tiktokapis.com/v2/post/publish/video/init/",
        json.dumps(payload).encode(),
        {"Authorization": f"Bearer {token}",
         "Content-Type": "application/json; charset=UTF-8"})
    d = (_json_body(body).get("data") or {})
    upload_url, publish_id = d.get("upload_url"), d.get("publish_id")
    if not upload_url or not publish_id:
        raise PublishError("TikTok không mở phiên đăng: " + str(_json_body(body))[:300])
    data = Path(path).read_bytes()
    for i in range(total_chunks):
        part = data[i * chunk:(i + 1) * chunk]
        start, end = i * chunk, i * chunk + len(part) - 1
        _http("PUT", upload_url, part,
              {"Content-Type": "video/mp4",
               "Content-Range": f"bytes {start}-{end}/{size}",
               "Content-Length": str(len(part))}, timeout=600)
    # Chờ TikTok xác nhận; chưa xác nhận thì báo lỗi thật, không giả xong.
    for _ in range(30):
        time.sleep(4)
        _, _, body = _http(
            "POST",
            "https://open.tiktokapis.com/v2/post/publish/status/fetch/",
            json.dumps({"publish_id": publish_id}).encode(),
            {"Authorization": f"Bearer {token}",
             "Content-Type": "application/json; charset=UTF-8"})
        st = ((_json_body(body).get("data") or {}).get("status") or "")
        if st == "PUBLISH_COMPLETE":
            ids = ((_json_body(body).get("data") or {})
                   .get("publicaly_available_post_id") or [])
            return (f"https://www.tiktok.com/video/{ids[0]}" if ids
                    else "https://www.tiktok.com/profile")
        if st in ("FAILED", "PUBLISH_FAILED"):
            raise PublishError("TikTok báo đăng thất bại: "
                               + str(_json_body(body))[:300])
    raise PublishError("TikTok chưa xác nhận đăng xong sau 2 phút "
                       f"(publish_id {publish_id}); kiểm tra lại trong app TikTok.")


# ---- Instagram Reels (Graph API resumable container) ----
def post_instagram(post, path):
    uid, token = _cred("INSTAGRAM_USER_ID"), _cred("INSTAGRAM_ACCESS_TOKEN")
    if not uid or not token:
        raise PublishError("Chưa kết nối Instagram.")
    form = urllib.parse.urlencode({
        "media_type": "REELS", "upload_type": "resumable",
        "caption": _caption(post, "instagram"),
        "access_token": token}).encode()
    _, _, body = _http("POST", f"https://graph.facebook.com/v21.0/{uid}/media",
                       form, {"Content-Type": "application/x-www-form-urlencoded"})
    d = _json_body(body)
    container, uri = d.get("id"), d.get("uri")
    if not container or not uri:
        raise PublishError("Instagram không tạo được container: " + str(d)[:300])
    size = Path(path).stat().st_size
    _http("POST", uri, Path(path).read_bytes(),
          {"Authorization": f"OAuth {token}", "offset": "0",
           "file_size": str(size)}, timeout=1200)
    for _ in range(30):
        time.sleep(4)
        q = urllib.parse.urlencode({"fields": "status_code",
                                    "access_token": token})
        _, _, body = _http("GET",
                           f"https://graph.facebook.com/v21.0/{container}?{q}")
        code = _json_body(body).get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise PublishError(f"Instagram xử lý video lỗi ({code}).")
    else:
        raise PublishError("Instagram chưa xử lý xong video sau 2 phút.")
    form = urllib.parse.urlencode({"creation_id": container,
                                   "access_token": token}).encode()
    _, _, body = _http("POST",
                       f"https://graph.facebook.com/v21.0/{uid}/media_publish",
                       form, {"Content-Type": "application/x-www-form-urlencoded"})
    mid = _json_body(body).get("id")
    if not mid:
        raise PublishError("Instagram không xác nhận đăng: "
                           + str(_json_body(body))[:300])
    q = urllib.parse.urlencode({"fields": "permalink", "access_token": token})
    try:
        _, _, body = _http("GET", f"https://graph.facebook.com/v21.0/{mid}?{q}")
        return _json_body(body).get("permalink") or "https://www.instagram.com/"
    except PublishError:
        return "https://www.instagram.com/"


def post_zalo(post, path):
    raise PublishError("Chưa kết nối chính thức Zalo: Zalo không có API đăng bài "
                       "cho tài khoản cá nhân, cần đăng nhập Zalo Web bằng mã QR "
                       "để đăng tay.")


ADAPTERS = {"facebook": post_facebook, "tiktok": post_tiktok,
            "youtube": post_youtube, "instagram": post_instagram,
            "zalo": post_zalo}


# ---- Đăng ảnh ----
def post_facebook_photo(post, paths):
    page, token = _cred("FACEBOOK_PAGE_ID"), _cred("FACEBOOK_PAGE_ACCESS_TOKEN")
    if not page or not token:
        raise PublishError("Chưa kết nối Facebook.")
    if len(paths) == 1:
        data, ctype = _multipart(
            {"access_token": token, "caption": _caption(post, "facebook"),
             "published": "false" if _privacy(post, "facebook") == "private" else "true"},
            "source", paths[0])
        _, _, body = _http("POST", f"https://graph.facebook.com/v21.0/{page}/photos",
                           data, {"Content-Type": ctype}, timeout=300)
        d = _json_body(body)
        pid = d.get("post_id") or d.get("id")
        if not pid:
            raise PublishError("Facebook không xác nhận ảnh: " + str(d)[:300])
        return f"https://www.facebook.com/{pid}"
    media_ids = []
    for path in paths:
        data, ctype = _multipart({"access_token": token, "published": "false"},
                                 "source", path)
        _, _, body = _http("POST", f"https://graph.facebook.com/v21.0/{page}/photos",
                           data, {"Content-Type": ctype}, timeout=300)
        mid = _json_body(body).get("id")
        if not mid:
            raise PublishError("Facebook không nhận một ảnh trong bộ: "
                               + str(_json_body(body))[:300])
        media_ids.append(mid)
    form = {"message": _caption(post, "facebook"), "access_token": token}
    for i, mid in enumerate(media_ids):
        form[f"attached_media[{i}]"] = json.dumps({"media_fbid": mid})
    _, _, body = _http("POST", f"https://graph.facebook.com/v21.0/{page}/feed",
                       urllib.parse.urlencode(form).encode(),
                       {"Content-Type": "application/x-www-form-urlencoded"})
    pid = _json_body(body).get("id")
    if not pid:
        raise PublishError("Facebook không xác nhận bài nhiều ảnh: "
                           + str(_json_body(body))[:300])
    return f"https://www.facebook.com/{pid}"


def _ig_wait_container(container, token):
    for _ in range(30):
        time.sleep(3)
        q = urllib.parse.urlencode({"fields": "status_code",
                                    "access_token": token})
        _, _, body = _http("GET",
                           f"https://graph.facebook.com/v21.0/{container}?{q}")
        code = _json_body(body).get("status_code")
        if code == "FINISHED":
            return
        if code in ("ERROR", "EXPIRED"):
            raise PublishError(f"Instagram xử lý ảnh lỗi ({code}).")
    raise PublishError("Instagram chưa xử lý xong ảnh.")


def post_instagram_photo(post, paths, public_urls):
    uid, token = _cred("INSTAGRAM_USER_ID"), _cred("INSTAGRAM_ACCESS_TOKEN")
    if not uid or not token:
        raise PublishError("Chưa kết nối Instagram.")
    if not public_urls or len(public_urls) != len(paths):
        raise PublishError("Instagram đăng ảnh cần link ảnh công khai: đặt biến "
                           "PUBLIC_BASE_URL là địa chỉ tool trên Railway.")
    story = post.get("format") == "story"
    def container(fields):
        form = urllib.parse.urlencode({**fields, "access_token": token}).encode()
        _, _, body = _http("POST", f"https://graph.facebook.com/v21.0/{uid}/media",
                           form, {"Content-Type": "application/x-www-form-urlencoded"})
        cid = _json_body(body).get("id")
        if not cid:
            raise PublishError("Instagram không tạo được container ảnh: "
                               + str(_json_body(body))[:300])
        return cid
    if story:
        cid = container({"media_type": "STORIES", "image_url": public_urls[0]})
    elif len(paths) == 1:
        cid = container({"image_url": public_urls[0],
                         "caption": _caption(post, "instagram")})
    else:
        children = [container({"image_url": u, "is_carousel_item": "true"})
                    for u in public_urls]
        for c in children:
            _ig_wait_container(c, token)
        cid = container({"media_type": "CAROUSEL",
                         "children": ",".join(children),
                         "caption": _caption(post, "instagram")})
    _ig_wait_container(cid, token)
    form = urllib.parse.urlencode({"creation_id": cid,
                                   "access_token": token}).encode()
    _, _, body = _http("POST",
                       f"https://graph.facebook.com/v21.0/{uid}/media_publish",
                       form, {"Content-Type": "application/x-www-form-urlencoded"})
    mid = _json_body(body).get("id")
    if not mid:
        raise PublishError("Instagram không xác nhận đăng ảnh: "
                           + str(_json_body(body))[:300])
    q = urllib.parse.urlencode({"fields": "permalink", "access_token": token})
    try:
        _, _, body = _http("GET", f"https://graph.facebook.com/v21.0/{mid}?{q}")
        return _json_body(body).get("permalink") or "https://www.instagram.com/"
    except PublishError:
        return "https://www.instagram.com/"


def post_tiktok_photo(post, paths, public_urls):
    token = _cred("TIKTOK_ACCESS_TOKEN")
    if not token:
        raise PublishError("Chưa kết nối TikTok.")
    if not public_urls:
        raise PublishError("TikTok đăng ảnh (photo mode) cần link ảnh công khai "
                           "trên tên miền đã xác minh với TikTok: đặt PUBLIC_BASE_URL "
                           "và xác minh tên miền trong TikTok app, chưa có thì tool "
                           "không đăng ảnh TikTok được.")
    privacy = {"public": "PUBLIC_TO_EVERYONE", "unlisted": "MUTUAL_FOLLOW_FRIENDS",
               "private": "SELF_ONLY"}[_privacy(post, "tiktok")]
    payload = {"post_info": {"title": _title(post, "tiktok"),
                             "description": _caption(post, "tiktok")[:4000],
                             "privacy_level": privacy, "disable_comment": False,
                             "auto_add_music": True},
               "source_info": {"source": "PULL_FROM_URL",
                               "photo_cover_index": 0,
                               "photo_images": public_urls},
               "post_mode": "DIRECT_POST", "media_type": "PHOTO"}
    _, _, body = _http("POST",
                       "https://open.tiktokapis.com/v2/post/publish/content/init/",
                       json.dumps(payload).encode(),
                       {"Authorization": f"Bearer {token}",
                        "Content-Type": "application/json; charset=UTF-8"})
    d = (_json_body(body).get("data") or {})
    publish_id = d.get("publish_id")
    if not publish_id:
        raise PublishError("TikTok không mở phiên đăng ảnh: "
                           + str(_json_body(body))[:300])
    for _ in range(30):
        time.sleep(4)
        _, _, body = _http(
            "POST", "https://open.tiktokapis.com/v2/post/publish/status/fetch/",
            json.dumps({"publish_id": publish_id}).encode(),
            {"Authorization": f"Bearer {token}",
             "Content-Type": "application/json; charset=UTF-8"})
        data = _json_body(body).get("data") or {}
        if data.get("status") == "PUBLISH_COMPLETE":
            ids = data.get("publicaly_available_post_id") or []
            return (f"https://www.tiktok.com/photo/{ids[0]}" if ids
                    else "https://www.tiktok.com/profile")
        if data.get("status") in ("FAILED", "PUBLISH_FAILED"):
            raise PublishError("TikTok báo đăng ảnh thất bại: "
                               + str(_json_body(body))[:300])
    raise PublishError("TikTok chưa xác nhận đăng ảnh sau 2 phút.")


def publish_photo(platform, post, paths, public_urls=None):
    if platform == "youtube":
        raise PublishError("YouTube không hỗ trợ đăng ảnh qua tool, chỉ đăng "
                           "video/Shorts.")
    if platform != "zalo" and not is_connected(platform):
        raise PublishError(f"Chưa kết nối {PLATFORMS[platform]['label']}.")
    if platform == "facebook":
        return post_facebook_photo(post, paths)
    if platform == "instagram":
        return post_instagram_photo(post, paths, public_urls or [])
    if platform == "tiktok":
        return post_tiktok_photo(post, paths, public_urls or [])
    if platform == "youtube":
        raise PublishError("YouTube không hỗ trợ đăng ảnh qua tool, chỉ đăng "
                           "video/Shorts.")
    if platform == "zalo":
        raise PublishError("Chưa kết nối chính thức Zalo: cần đăng nhập Zalo Web "
                           "bằng mã QR để đăng ảnh tay.")
    raise PublishError(f"Nền tảng không hỗ trợ: {platform}")


def publish(platform, post, path):
    """Đăng 1 nền tảng. Trả URL bài đăng khi nền tảng xác nhận thật."""
    if platform not in ADAPTERS:
        raise PublishError(f"Nền tảng không hỗ trợ: {platform}")
    if platform != "zalo" and not is_connected(platform):
        raise PublishError(f"Chưa kết nối {PLATFORMS[platform]['label']}.")
    return ADAPTERS[platform](post, Path(path))
